# The scene state machine of a side-story stage: its rooms, doors, mazes, fight end, battle tasks and collectible NPCs.

from typing import Optional
import random
import re
import time

from features.archive import compendium
from core import seri
from features.story_data import sidestory
import state_store
from features.story_data import storychap
from core import task_states

# The name of a door area in a scene, "tp" and the direction the player leaves by.
# The client's scene scripts name their door areas this way, and the number is the source direction of the door.
TP_AREA = re.compile(r"^tp(\d+)$")

# The scene calls that report a battle task; the fight session hands them to the machine.
# They are the three calls the stages' task scripts make.
TASK_METHODS = ("accept_task_group", "battle_condition_update", "complete_task")
# The state of a battle task that was received and is being worked on, as the client numbers it.
TASK_RECEIVE = task_states.IN_PROGRESS
# The state of a battle task whose conditions are done, as the client numbers it.
TASK_COMPLETE = task_states.CLAIMABLE


# Runs one side-story stage for one fight session.
# It follows the player through the stage's rooms, answers the doors the player walks into and counts battle tasks.
# Story chapters and the prologue build on it, which is why their machines are subclasses.
class SideStoryMachine:
    # `fight` is the fight session, `epi_id` the stage; `stage` is the stage data when it is not in the side-story table.
    def __init__(self, fight, epi_id: int, stage: Optional[dict] = None) -> None:
        self._fight = fight    # the fight session this follows
        self.epi = epi_id    # the stage id
        self.stage = stage if stage is not None else sidestory.STAGES[epi_id]    # the floors, rooms and tasks of the stage
        self.cleared: set = set()    # the (floor, room) pairs whose fight ended, which a returning player finds passed
        self.stage_done = False    # whether the stage's clear was recorded, which happens once
        self.tasks: dict = {}    # the battle tasks received, by id, each with its state and progress
        self.accepted_groups: set = set()    # the task groups the scripts accepted, so a group is accepted once
        self.track_task_id = 0    # the task shown on the screen's banner
        self.maze_failed_idx = 0    # the step of a group maze the player failed, which the punishment room's exit returns to
        self.ambush = False    # whether the player is in a punishment room, which nothing reads yet
        self.collected_npcs: set = set()    # the collectible NPCs already granted, so each is granted once
        self.maze_cnt = 0    # the right picks in the maze the player is in
        self.maze_done: set = set()    # the (floor, room) pairs of the mazes solved
        self.cond_counts: dict = {}    # the battle conditions counted by id, credited to a task received later
        self.stage_timer_started = False    # whether the fight session started this stage's clear timer

    # Writes a log line with the stage's id, so lines of different stages tell apart.
    def log(self, msg: str) -> None:
        self._fight.log(f"[ss {self.epi}] {msg}")

    # The floor of the stage on the map `map_id`, or None when the stage has none.
    def _floor(self, map_id: int):
        for fl in self.stage["floors"]:
            if fl["map_id"] == map_id:
                return fl
        return None

    # The room `room_num` of the floor on the map `map_id`, or None when the stage has none.
    def _room(self, map_id: int, room_num):
        fl = self._floor(map_id)
        return fl["rooms"].get(str(room_num)) if fl else None

    # Whether `fl` is the last floor of the stage, whose end door leads nowhere.
    def _is_last_floor(self, fl: dict) -> bool:
        return fl["floor_idx"] == len(self.stage["floors"])

    # Where the player is: the floor and room of the stage, and the (floor, room) key.
    # The floor and room are None when the player is in no room of the stage.
    def _cur(self) -> tuple:
        fight = self._fight
        fl = self._floor(fight.current_floor_id)
        room = fl["rooms"].get(str(fight.current_room_num)) if fl else None
        return fl, room, (fight.current_floor_id, fight.current_room_num)

    # Moves the player to the room `room_num` of the floor on `map_id`, with that room's own state.
    # Doors made, waves killed and the fight end are per room, so they start again; a room cleared before reads as ended.
    def _move_to(self, map_id: int, room_num: int) -> None:
        fight = self._fight
        fight.current_floor_id = map_id
        fight.current_room_num = room_num
        fight._tp_points_created = set()
        fight._tp_points_to_reveal = []
        fight.wave_kill_count = 0
        fight.fight_end_seen = (map_id, room_num) in self.cleared

    # The door directions of `room`: its connections, and its end door unless `fl` is the last floor.
    def _exit_dirs(self, fl: dict, room: dict) -> list:
        dirs = [int(d) for d in room["connections"]]
        if room["end_dir"] > 0 and not self._is_last_floor(fl):
            dirs.append(room["end_dir"])
        return dirs

    # The room number of the maze that `room` belongs to, or None when it is in no maze.
    # `key` is the room's (floor, room) key; a maze room is its own origin, and the rooms of its steps name it.
    def _maze_origin(self, key: tuple, room: dict):
        if "maze" in room:
            return key[1]
        return room.get("maze_origin")

    # Whether the maze `room` belongs to is still unsolved; a punishment room is never part of the solving.
    def _maze_unsolved(self, fl: dict, room: dict, key: tuple) -> bool:
        if room.get("maze_punishment"):
            return False
        origin = self._maze_origin(key, room)
        return origin is not None and (fl["map_id"], origin) not in self.maze_done

    # Whether the door `d` of `room` leads back to a room already cleared, which some stages do not allow.
    # Those are the stages listed as no-backtrack, and the hard stages on a floor of a chain.
    def _is_backtrack(self, fl: dict, room: dict, d: int) -> bool:
        if room.get("maze_punishment"):
            return False
        if self.epi not in sidestory.NO_BACKTRACK_STAGES:
            if self.epi not in sidestory.HARD_STAGES or not storychap.floor_is_chain(fl):
                return False
        conn = room["connections"].get(str(d))
        return bool(conn) and (fl["map_id"], conn["target_room_num"]) in self.cleared

    # Makes the doors of `room` that the player may take after its fight ended.
    # An unsolved maze shows its waypoints, a door the room's own script opens waits for it, and a way back is left out.
    def _open_exits(self, fl: dict, room: dict, key: tuple) -> None:
        fight = self._fight
        if self._maze_unsolved(fl, room, key):
            for d in sidestory.MAZE_WAYPOINTS:
                fight.transitions._push_create_tp_point(f"tp{d}", d)
            return
        gated_dirs = set(room.get("fight_end_gated_dirs") or [])
        opened = fight._appoint_tp_dirs_opened.get(key, {})
        for d in self._exit_dirs(fl, room):
            if self._is_backtrack(fl, room, d):
                self.log(f"exit tp{d} of room {key[1]} not created: it leads back to an already cleared room "
                         f"(no backtracking in this stage)")
                continue
            if d in gated_dirs and not opened.get(d):
                fight.transitions._push_hide_tp_point_effect(d)
                self.log(f"exit tp{d} of room {key[1]} withheld: its own script opens it (FIGHT_END -> OPEN_APPOINT_TP_DIR)")
                continue
            fight.transitions._push_create_tp_point(f"tp{d}", d)

    # Scene ready: a room cleared before gets its passed state and doors back, a fresh room is only logged.
    def on_scene_ready(self) -> None:
        fight = self._fight
        fl, room, key = self._cur()
        if room is None:
            self.log(f"scene_ready in an unknown room (floor {key[0]}, room_num {key[1]}) -- tracking not on this stage's data")
            return
        if key in self.cleared:
            fight.fight_end_seen = True
            fight.transitions._push_room_pass_status(1)
            self._open_exits(fl, room, key)
            self.log(f"scene_ready: room {key[1]} (id {room['room_id']}) already cleared this run -- passed state + exits restored")
        else:
            self.log(f"scene_ready: room {key[1]} (id {room['room_id']}, floor {fl['floor_idx']}/{len(self.stage['floors'])}) fresh")

    # The player walked into the door area `area_key`: answers whether the machine handled it, and takes the door when it is open.
    # An area that is no door is not the machine's.
    # A crossing is ignored during a transition, in an unknown room, or through a missing, locked or backward door.
    # A crossing before the room's fight ended is ignored too.
    # The answer is then still True, so that nothing else acts on the crossing.
    def on_judge_tp(self, area_key: str) -> bool:
        match = TP_AREA.match(area_key) if isinstance(area_key, str) else None
        if not match:
            return False
        src_dir = int(match.group(1))
        if self._transition_blocks(area_key):
            return True
        fl, room, key = self._cur()
        if room is None:
            self.log(f"judge_tp {area_key}: unknown current room (floor {key[0]}, room_num {key[1]}) -- ignored")
            return True
        if self._maze_unsolved(fl, room, key) and src_dir in sidestory.MAZE_WAYPOINTS:
            return self._maze_pick(fl, room, key, area_key, src_dir)
        target = self._door_target(fl, room, key, area_key, src_dir)
        if target is None:
            return True
        if not self._fight.fight_end_seen:
            self.log(f"judge_tp {area_key}: room {key[1]} has not reported its fight_end (nor opened this exit by script) "
                     f"-- no gs2c_tp_room (the client would reject the entry after fading out)")
            return True
        self._take_door(fl, room, key, area_key, src_dir, target)
        return True

    # Whether a transition still running makes the door `area_key` ignored, clearing the guard when it has run too long.
    # The guard is cleared after the session's timeout because a scene that never got ready would keep it set for good.
    def _transition_blocks(self, area_key: str) -> bool:
        fight = self._fight
        if not fight._tp_transition_in_flight:
            return False
        since = fight._tp_transition_in_flight_since
        if since is not None and time.time() - since >= fight.TP_INFLIGHT_TIMEOUT_SECONDS:
            self.log(f"judge_tp {area_key}: in-flight guard set {time.time() - since:.0f}s with no scene_ready -- self-clearing")
            fight._tp_transition_in_flight = False
            fight._tp_transition_in_flight_since = None
            return False
        self.log(f"judge_tp {area_key}: ignored, a transition is already in flight")
        return True

    # The (floor, room) that the door in direction `src_dir` of `room` leads to, or None, logged, when it cannot be taken.
    # The end door leads to the next floor's start room; any other door leads along the room's connection.
    def _door_target(self, fl: dict, room: dict, key: tuple, area_key: str, src_dir: int) -> Optional[tuple]:
        if room["end_dir"] > 0 and src_dir == room["end_dir"]:
            if self._is_last_floor(fl):
                self.log(f"judge_tp {area_key}: the last floor's end exit -- nothing to enter "
                         f"(the stage is finished by clearing this room), ignored")
                return None
            nxt = self.stage["floors"][fl["floor_idx"]]
            return (nxt["map_id"], nxt["start_room_num"])
        conn = room["connections"].get(str(src_dir))
        if conn is None:
            self.log(f"judge_tp {area_key}: room {key[1]} has no exit in direction {src_dir} -- ignored (a decoy trigger area)")
            return None
        if conn["locked"]:
            self.log(f"judge_tp {area_key}: connection to room {conn['target_room_num']} is locked in the client data -- ignored")
            return None
        if self._is_backtrack(fl, room, src_dir):
            self.log(f"judge_tp {area_key}: leads back to cleared room {conn['target_room_num']} -- ignored "
                     f"(no backtracking in this stage)")
            return None
        return (fl["map_id"], conn["target_room_num"])

    # Takes the open door `area_key`: tells the gate, arms the transition and moves the player to `target`.
    # Leaving a punishment room first sends the player back to the maze room, or to the step that failed in a group maze.
    def _take_door(self, fl: dict, room: dict, key: tuple, area_key: str, src_dir: int, target: tuple) -> None:
        fight = self._fight
        if room.get("maze_punishment"):
            target = self._leave_punishment_room(fl, room, target)
        fight.transitions._push_create_tp_point(area_key, src_dir)
        gate_session = fight._gate_session()
        if gate_session is not None and fight.account_id:
            gate_session.fight_link.push_tp_room({"tower_id": self.stage["tower_id"], "floor_idx": fl["floor_idx"],
                                                  "room_num": self._client_room(fl, key[1]), "src_tp_dir": src_dir})
            self.log(f"judge_tp {area_key}: pushed gs2c_tp_room (floor_idx {fl['floor_idx']}, "
                     f"room_num {self._client_room(fl, key[1])}, src_tp_dir {src_dir}) -> floor {target[0]} room_num {target[1]}")
        else:
            self.log(f"WARNING: judge_tp {area_key}: no live gate session, gs2c_tp_room DROPPED")
        fight.transitions._arm_tp_transition()
        self._move_to(*target)

    # The room the player returns to out of the punishment room `room`, with its room data pushed to the client.
    # A group maze returns to the step that failed, which is made fresh again; the other mazes return to `target` as given.
    def _leave_punishment_room(self, fl, room, target):
        mz = fl["rooms"][str(room["maze_origin"])]["maze"]
        if mz.get("style") == "group":
            target = (fl["map_id"], mz["step_keys"][self.maze_failed_idx])
            self.cleared.discard(target)
        self._refresh_room(fl, target[1])
        self.ambush = False
        return target

    # Pushes the maze counters to the client: the picks made against the limit, on the evacuate line, or the explore line.
    # The explore line is for a group maze, which `explore_limit` gives its steps; a failed push is only logged.
    def _push_maze_data(self, explore_limit=None) -> None:
        try:
            if explore_limit:
                body = {"evacuate_cnt": 0, "explore_cnt": self.maze_cnt, "evacuate_cnt_limit": 0, "explore_cnt_limit": explore_limit}
            else:
                body = {"evacuate_cnt": self.maze_cnt, "explore_cnt": 0,
                        "evacuate_cnt_limit": sidestory.MAZE_PICK_LIMIT, "explore_cnt_limit": 0}
            self._fight.push("gs2c_update_maze_data", body)
        except Exception as e:
            self.log(f"update_maze_data push failed: {e}")

    # The room number the client knows `room_num` by: a maze's own steps and its punishment room appear as the maze room.
    def _client_room(self, fl: dict, room_num: int) -> int:
        r = fl["rooms"].get(str(room_num))
        return r["maze_origin"] if r and r.get("maze_origin") else room_num

    # Tells the gate that the player crossed the door `src_dir` out of the room `room_num`, and arms the transition.
    # A push with no gate session to take it is dropped and logged.
    def _push_tp(self, fl, room_num, src_dir) -> None:
        room_num = self._client_room(fl, room_num)
        fight = self._fight
        gate_session = fight._gate_session()
        if gate_session is not None and fight.account_id:
            gate_session.fight_link.push_tp_room({"tower_id": self.stage["tower_id"], "floor_idx": fl["floor_idx"],
                                                  "room_num": room_num, "src_tp_dir": src_dir})
        else:
            self.log("WARNING: no live gate session, gs2c_tp_room DROPPED")
        fight.transitions._arm_tp_transition()

    # Sends the client the data of the room `room_num` again, with its exit open or not, as the gate's room list.
    def _refresh_room(self, fl, room_num, room_tp_open: bool = True) -> None:
        gate_session = self._fight._gate_session()
        if gate_session is not None and self._fight.account_id:
            room = fl["rooms"][str(room_num)]
            info = sidestory.room_info(self._client_room(fl, room_num), room["room_id"], room)
            info["room_tp_open"] = room_tp_open
            gate_session.fight_link.push_room_info(info)

    # Forgets the saved scene variables of the punishment room, so the room starts fresh; `what` names the room in a failure log.
    def _wipe_punishment_room(self, fl, room_num, what: str) -> None:
        try:
            if self._fight.account_id:
                state_store.forget_room_scene_vars(self._fight.account_id, fl["map_id"], room_num)
        except Exception as e:
            self.log(f"{what} state wipe failed: {e}")

    # The player took a door of an unsolved maze room: answers True, having judged the pick right or wrong.
    # A pick before the room's fight ended, or during a transition, is ignored. The style of the maze decides how it is judged.
    def _maze_pick(self, fl, room, key, area_key, src_dir):
        fight = self._fight
        if not fight.fight_end_seen:
            self.log(f"judge_tp {area_key}: maze room {key[1]} not entered yet (no fight_end) -- ignored")
            return True
        if fight._tp_transition_in_flight:
            return True
        if fl["rooms"][str(self._maze_origin(key, room))]["maze"].get("style") == "group":
            return self._maze_pick_group(fl, room, key, area_key, src_dir)
        if src_dir == sidestory.MAZE_CORRECT_DIR:
            self._pick_right(fl, room, key, area_key)
        else:
            self._pick_wrong(fl, room, area_key)
        return True

    # A right pick in a plain maze: counts it, and either loops the room or, at the limit, solves the maze.
    def _pick_right(self, fl, room, key, area_key) -> None:
        self.maze_cnt += 1
        self.log(f"maze CORRECT pick {area_key}: {self.maze_cnt}/{sidestory.MAZE_PICK_LIMIT}")
        self._push_maze_data()
        if self.maze_cnt >= sidestory.MAZE_PICK_LIMIT:
            mz = room["maze"]
            self.maze_done.add(key)
            self.log(f"maze SOLVED -- through src dir {sidestory.MAZE_COMPLETE_DIR} to room {mz['forward_room_num']}")
            self._push_tp(fl, key[1], sidestory.MAZE_COMPLETE_DIR)
            self._move_to(fl["map_id"], mz["forward_room_num"])
        else:
            d = random.choice(sidestory.MAZE_LOOP_DIRS)
            self._push_tp(fl, key[1], d)
            self._move_to(*key)
            self._fight.fight_end_seen = True

    # A wrong pick in a plain maze: resets the count and sends the player to the ambush room, with its state wiped.
    def _pick_wrong(self, fl, room, area_key) -> None:
        self.maze_cnt = 0
        self.log(f"maze WRONG pick {area_key}: count reset, to the ambush room")
        self._push_maze_data()
        pk = (fl["map_id"], room["maze"]["punish_room_num"])
        self.cleared.discard(pk)
        self._wipe_punishment_room(fl, pk[1], "ambush room")
        self._refresh_room(fl, pk[1])
        self._push_tp(fl, pk[1], 2)
        self.ambush = True
        self._move_to(*pk)

    # Judges a pick in a group maze, whose steps each have their own right door, and answers True.
    def _maze_pick_group(self, fl, room, key, area_key, src_dir) -> bool:
        origin = self._maze_origin(key, room)
        mz = fl["rooms"][str(origin)]["maze"]
        idx = room.get("maze_step", 0)
        steps, n = mz["steps"], mz["n"]
        if src_dir == steps[idx]["correct_dir"]:
            self._group_right(fl, origin, mz, idx, area_key, src_dir)
        else:
            self._group_wrong(fl, mz, idx, area_key)
        return True

    # A right pick on step `idx` of the group maze `mz` that starts at room `origin`.
    # It goes on to the next step, or solves the maze on the last.
    def _group_right(self, fl, origin, mz, idx, area_key, src_dir) -> None:
        steps, n = mz["steps"], mz["n"]
        self.maze_cnt = max(self.maze_cnt, idx + 1)
        self.log(f"maze (group) CORRECT pick {area_key} on step {idx + 1}/{n}")
        self._push_maze_data(explore_limit=n)
        if idx == n - 1:
            self.maze_done.add((fl["map_id"], origin))
            self.log(f"maze (group) SOLVED -- on to room {mz['forward_room_num']}")
            self._push_tp(fl, origin, src_dir)
            self._move_to(fl["map_id"], mz["forward_room_num"])
        else:
            nk = (fl["map_id"], mz["step_keys"][idx + 1])
            self.cleared.discard(nk)
            self._refresh_room(fl, nk[1])
            self._push_tp(fl, nk[1], next(d for d in sidestory.MAZE_WAYPOINTS if d != steps[idx + 1]["correct_dir"]))
            self._move_to(*nk)

    # A wrong pick on step `idx` of the group maze `mz`: remembers the step and sends the player to the punishment room.
    # The punishment room's exit returns to the step, which `_leave_punishment_room` reads.
    def _group_wrong(self, fl, mz, idx, area_key) -> None:
        self.maze_failed_idx = idx
        pk = (fl["map_id"], mz["punish_room_num"])
        self.log(f"maze (group) WRONG pick {area_key} on step {idx + 1}/{mz['n']}: to the punishment room (its exit returns here)")
        self.cleared.discard(pk)
        self._wipe_punishment_room(fl, pk[1], "punishment room")
        self._refresh_room(fl, pk[1])
        self._push_tp(fl, pk[1], int(next(iter(fl["rooms"][str(pk[1])]["connections"]))))
        self.ambush = True
        self._move_to(*pk)

    # The game reports a move to the room `body["room_num"]` of the floor `body["floor_idx"]`: follows it when the stage has it.
    # `by_map` is set for a move from the chapter map panel, which counts the room as cleared.
    def on_tp_next_room(self, body: dict, by_map: bool = False) -> None:
        fight = self._fight
        fi, rn = body.get("floor_idx"), body.get("room_num")
        floors = self.stage["floors"]
        if not (isinstance(fi, int) and 1 <= fi <= len(floors) and rn is not None and str(rn) in floors[fi - 1]["rooms"]):
            self.log(f"tp_next_room floor_idx={fi} room_num={rn}: not on this stage's data -- tracking unchanged")
            return
        fl = floors[fi - 1]
        if int(rn) == (fl["rooms"].get(str(fight.current_room_num)) or {}).get("maze_origin", -1):
            rn = fight.current_room_num
        if by_map:
            self.cleared.add((fl["map_id"], int(rn)))
        self._move_to(fl["map_id"], int(rn))
        self.log(f"tp_next_room{' (map panel)' if by_map else ''}: now in floor {fi} room_num {rn} "
                 f"(id {fl['rooms'][str(rn)]['room_id']}), cleared before: {fight.fight_end_seen}")

    # The arguments of a scene call as a list, empty when the call carries none or they cannot be read.
    @staticmethod
    def unpack_args(body: dict):
        try:
            return seri.unpack(body.get("pack_args", "")) or []
        except Exception:
            return []

    # The room's fight ended: answers the client, records the room as cleared and the stage when it is the last room.
    # A lost fight is only answered, and a fight in a room the stage lacks is only answered as won.
    def on_fight_end(self, body: dict) -> None:
        fight = self._fight
        args = self.unpack_args(body)
        if args and args[0] is False:
            self.log("fight_end reported as a LOSS -- gs2c_fight_end(is_win=False), no clear bookkeeping")
            try:
                fight.push("gs2c_fight_end", {"is_win": False})
            except Exception as e:
                self.log(f"loss push failed: {e}")
            fight._indep_fight_start_time = None
            return
        fl, room, key = self._cur()
        if room is None:
            self.log(f"fight_end in an unknown room (floor {key[0]}, room_num {key[1]}) -- answering gs2c_fight_end only")
            fight.push("gs2c_fight_end", {"is_win": True})
            return
        fight.fight_end_seen = True
        self.cleared.add(key)
        final = room["end_dir"] > 0 and self._is_last_floor(fl)
        if final and not self.stage_done:
            self._record_stage_clear(key)
        else:
            self.log(f"fight_end in room {key[1]} (id {room['room_id']}): room cleared" + ("" if not final else " (stage already recorded)"))
        fight.push("gs2c_fight_end", {"is_win": True})
        self._open_exits(fl, room, key)

    # Records the stage as cleared, once, with the time, damage, deaths, blows and condition progress of the run.
    # A failed record is logged and the fight end goes on.
    def _record_stage_clear(self, key: tuple) -> None:
        fight = self._fight
        self.stage_done = True
        elapsed = (time.time() - fight._indep_fight_start_time) if fight._indep_fight_start_time is not None else None
        gate_session = fight._gate_session()
        if gate_session is not None:
            try:
                gate_session.stage_results.own_stage_ended(
                    self.epi, True, elapsed_seconds=elapsed, damage_record=fight.combat._build_damage_record(),
                    died_hero_count=len(fight._died_hero_uuids), blow_count=fight._linear_blow_count,
                    condition_progress=dict(fight._linear_condition_progress))
            except Exception as e:
                self.log(f"stage-clear bookkeeping failed (fight_end handling still proceeds): {e}")
        fight._indep_fight_start_time = None
        self.log(f"fight_end in the END room {key[1]} of the last floor -- STAGE CLEARED (elapsed {elapsed})")

    # The group, the group's tasks and the task of the id `task_id`, or three Nones when no group of the stage has it.
    def _group_of(self, task_id: int) -> tuple:
        for gid, tasks in self.stage["task_groups"].items():
            for t in tasks:
                if t["id"] == task_id:
                    return gid, tasks, t
        return None, None, None

    # The progress of a task as the client lists it: each condition of `cfg` with the count so far.
    def _condition_progress(self, task_id: int, cfg: dict) -> list:
        return [{"id": c["id"], "progress": int(self.tasks[task_id]["progress"].get(c["id"], 0))} for c in cfg["conds"]]

    # Sends the client the whole battle task list again, with the task shown on the banner.
    # A task that no group of the stage has is left out.
    def push_task_list(self) -> None:
        tl = []
        for tid, t in self.tasks.items():
            _, _, cfg = self._group_of(tid)
            if cfg is None:
                continue
            tl.append({"id": tid, "state": t["state"], "dur_value": 0, "progress": self._condition_progress(tid, cfg)})
        self._fight.push("gs2c_battle_task_list", {"task_list": tl, "mark_task": self.track_task_id})
        self.log(f"battle task list re-synced to the client: {[(x['id'], x['state']) for x in tl]}, tracking {self.track_task_id}")

    # Sends the client one task's state, and marks it on the banner the first time it is received.
    def _push_task(self, task_id: int, cfg: dict) -> None:
        t = self.tasks[task_id]
        task = {"id": task_id, "state": t["state"], "dur_value": 0, "progress": self._condition_progress(task_id, cfg)}
        self._fight.push("gs2c_battle_task_info", {"task": task})
        if t["state"] == TASK_RECEIVE and not t.get("marked"):
            t["marked"] = True
            self.track_task_id = task_id
            self._fight.push("gs2c_update_mark_task", {"task_id": task_id})

    # Whether every condition of the task `cfg` has reached its value; a task with no conditions is never done by progress.
    def _task_done(self, task_id: int, cfg: dict) -> bool:
        return bool(cfg["conds"]) and all(self.tasks[task_id]["progress"].get(c["id"], 0) >= c["value"] for c in cfg["conds"])

    # Receives the task `task_id` of config `cfg`, crediting the conditions counted before, and completes it when they suffice.
    def _receive_task(self, task_id: int, cfg: dict) -> None:
        if task_id in self.tasks:
            return
        self.tasks[task_id] = {"state": TASK_RECEIVE, "progress": {c["id"]: self.cond_counts.get(c["id"], 0) for c in cfg["conds"]}}
        self.log(f"battle task {task_id} received"
                 + (f" (conditions {[(c['id'], c['value']) for c in cfg['conds']]})" if cfg["conds"] else ""))
        if self._task_done(task_id, cfg):
            self._complete_task(task_id, cfg)
        else:
            self._push_task(task_id, cfg)

    # Completes the task `task_id`, and receives the task that follows it in its group.
    def _complete_task(self, task_id, cfg: dict) -> None:
        gid, tasks, _ = self._group_of(task_id)
        t = self.tasks.setdefault(task_id, {"state": TASK_RECEIVE, "progress": {}})
        if t["state"] == TASK_COMPLETE:
            return
        t["state"] = TASK_COMPLETE
        self._push_task(task_id, cfg)
        self.log(f"battle task {task_id} COMPLETE (the client fires its FINISH_TASH event)")
        for nxt in tasks:
            if nxt.get("pre") == task_id and nxt["id"] not in self.tasks:
                self._receive_task(nxt["id"], nxt)
                break

    # The NPC id of the God NPC of the stage, or None when the stage has a tower character instead.
    def god_npc_id(self) -> Optional[int]:
        return None if self.stage.get("tower_char_id") else sidestory.GOD_NPC_DEFAULT

    # The battle item that the NPC `npc_id` drops when it is a collectible, or None.
    def drop_item_for(self, npc_id):
        return compendium.fixed_drop_item(npc_id)

    # The player interacted with the NPC `npc_id`: runs its choice, and grants its compendium entry when it is a collectible.
    # `args` are the interaction's arguments; action 1 only starts the interaction, which grants nothing.
    def on_npc_interact(self, npc_id, args=None) -> None:
        if sidestory.CHOOSE_NPCS.get(npc_id):
            self._run_choice(npc_id, args)
        item = compendium.fixed_drop_item(npc_id)
        cid = compendium.collection_for_item(item) if item else None
        action = args[0].get("action") if isinstance(args, (list, tuple)) and args and isinstance(args[0], dict) else None
        if action == 1 or npc_id in self.collected_npcs:
            return
        if cid is None:
            if item:
                self.log(f"collectible NPC {npc_id} drops battle item {item}, which has no compendium entry -- nothing granted")
            return
        self.collected_npcs.add(npc_id)
        self._grant_collectible(npc_id, item, cid)

    # Runs the option the player picked at the choice NPC `npc_id`, and notes whether the NPC stays choosable.
    # The option decides that: some options keep the choice open, the others end it.
    def _run_choice(self, npc_id, args) -> None:
        path = sidestory.CHOOSE_NPCS.get(npc_id)
        opt = None
        if isinstance(args, (list, tuple)) and args and isinstance(args[0], dict):
            opt = args[0].get("option_index")
        if not isinstance(opt, int):
            self.log(f"choice NPC {npc_id}: interact without an option_index ({args!r}) -- nothing to run")
            return
        self._fight.push("gs2c_call_scene", {"method": "on_npc_choose", "pack_args": seri.pack(opt, path)})
        self.log(f"choice NPC {npc_id}: option {opt} -> on_npc_choose({opt}, {path!r})")
        retained = sidestory.CHOOSE_RETAIN.get(npc_id, {}).get(opt)
        kept = getattr(self._fight, "_choose_retained", None)
        if kept is None:
            kept = self._fight._choose_retained = set()
        if retained:
            kept.add(npc_id)
        else:
            kept.discard(npc_id)
        self.log(f"choice NPC {npc_id}: option {opt} {'keeps the NPC choosable' if retained else 'ends the choice'}")

    # Grants the compendium entry `cid` of the collectible NPC `npc_id`, which drops the battle item `item`.
    # With no gate session to take the grant, it is dropped and logged.
    def _grant_collectible(self, npc_id, item: int, cid) -> None:
        gate_session = self._fight._gate_session()
        if gate_session is not None and self._fight.account_id:
            added = gate_session.archive.grant_collection(cid)
            self.log(f"collectible NPC {npc_id} -> battle item {item} -> compendium entry {cid} ({'new' if added else 'already owned'})")
        else:
            self.log(f"WARNING: collectible NPC {npc_id} (compendium entry {cid}): no live gate session, grant DROPPED")

    # A battle task scene call from the stage's scripts: accepting a task group, counting a battle condition or completing a task.
    def on_task_call(self, method, body: dict) -> None:
        args = self.unpack_args(body)
        if method == "accept_task_group":
            self._accept_task_group(args)
        elif method == "battle_condition_update":
            self._update_condition(args)
        elif method == "complete_task":
            self._script_completes_task(args)

    # Accepts the task group `args[0]`, which receives its first task whose predecessor is complete; a group is accepted once.
    def _accept_task_group(self, args) -> None:
        gid = int(args[0]) if args and args[0] is not None else None
        tasks = self.stage["task_groups"].get(str(gid)) if gid is not None else None
        if not tasks:
            self.log(f"accept_task_group({gid}): not a group of this stage's scripts -- ignored")
        elif gid in self.accepted_groups:
            self.log(f"accept_task_group({gid}): already accepted this run")
        else:
            self.accepted_groups.add(gid)
            first = next((t for t in tasks if t["id"] not in self.tasks
                          and (not t.get("pre") or (self.tasks.get(t["pre"]) or {}).get("state") == TASK_COMPLETE)), None)
            self.log(f"accept_task_group({gid}): {len(tasks)} task(s)")
            if first is not None:
                self._receive_task(first["id"], first)

    # Counts the battle condition `args[0]` up by `args[1]`, and moves the received tasks that name it along.
    # The count is kept, so a task received later is credited with it.
    def _update_condition(self, args) -> None:
        if len(args) < 2 or args[0] is None:
            self.log(f"battle_condition_update: unusable args {args}")
            return
        cid, val = int(args[0]), int(args[1] if args[1] is not None else 1)
        self.cond_counts[cid] = self.cond_counts.get(cid, 0) + val
        hit = False
        for tid, t in list(self.tasks.items()):
            if t["state"] != TASK_RECEIVE:
                continue
            gid, tasks, cfg = self._group_of(tid)
            if cfg is None or cid not in [c["id"] for c in cfg["conds"]]:
                continue
            hit = True
            t["progress"][cid] = t["progress"].get(cid, 0) + val
            need = next(c["value"] for c in cfg["conds"] if c["id"] == cid)
            self.log(f"battle_condition_update({cid}, +{val}): task {tid} progress {t['progress'][cid]}/{need}")
            if self._task_done(tid, cfg):
                self._complete_task(tid, cfg)
            else:
                self._push_task(tid, cfg)
        if not hit:
            self.log(f"battle_condition_update({cid}, +{val}): no active task names this condition (counted for a task received later)")

    # The script completes the task `args[0]`, which it may do for a task that was never received.
    def _script_completes_task(self, args) -> None:
        tid = int(args[0]) if args and args[0] is not None else None
        gid, tasks, cfg = self._group_of(tid) if tid is not None else (None, None, None)
        if cfg is None:
            self.log(f"complete_task({tid}): not a task of this stage's groups -- ignored")
        else:
            if tid not in self.tasks:
                self.log(f"complete_task({tid}): the script completes a task that was never received -- completing it anyway")
            self._complete_task(tid, cfg)
