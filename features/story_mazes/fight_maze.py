# The maze moves of a fight: loading rooms, wrong picks, the banner and leaving a completed maze room.

import random

from core import floors
from features.story_data import chapter1 as story_ch1
from features.story_mazes import data as maze_tables
import state_store


# The maze behaviour of a fight.
class MazeTransitions:
    # The door list of the chapter 2 punishment room: every door leads to room 13 but door 3, which returns to the maze room.
    def _f3_punishment_connect(self) -> list:
        _ret = self._fight._maze_punishment_return or 5
        return [
            {"src_dir": 1, "target_dir": 1, "target_room_num": 13},
            {"src_dir": 2, "target_dir": 1, "target_room_num": 13},
            {"src_dir": 3, "target_dir": 1, "target_room_num": _ret},
            {"src_dir": 4, "target_dir": 1, "target_room_num": 13},
        ]

    # Sends the room info of a native maze room with its exits open, so the game lets the player leave.
    # The punishment room of chapter 2 gets its own door list.
    def _push_maze_room_open(self, floor_id: int, room_num: int) -> None:
        info = (maze_tables.CHAPTER_2_ROOMS.get(room_num) if floor_id == 102301
                else maze_tables.FLOOR_1015_ROOMS.get(room_num))
        if info is None:
            self._fight.log(f"[fs] _push_maze_room_open: no native-maze-room entry for "
                     f"(floor_id={floor_id}, room_num={room_num})")
            return
        _connect = (self._f3_punishment_connect()
                    if (floor_id, room_num) == (102301, 13)
                    else [{"src_dir": s, "target_dir": t, "target_room_num": r}
                          for (s, t, r) in info["connect"]])
        room_info = {
            "room_num": room_num, "room_id": info["room_id"], "status": 0,
            "pack_custom_info": "", "pack_special_status": "",
            "random_room": False, "random_room_connect": [], "lock_list": [],
            "maze_room": True,
            "maze_room_connect": _connect,
            "room_tp_open": True, "maze_room_status": 0, "maze_room_group_id": 0,
        }
        gate_session = self._fight._gate_session()
        if gate_session is not None:
            gate_session.fight_link.push_room_info(room_info)
            self._fight.log(f"[fs] maze room {room_num} (native) -- pushed refresh_roominfo "
                     f"room_tp_open=True maze_room_status=0 (exit openable, "
                     f"check_create_tp_point stays valid)")
        else:
            self._fight.log(f"[fs] WARNING: _push_maze_room_open -- no live gate session, "
                     f"refresh_roominfo DROPPED (room_num={room_num})")

    # The counters of the maze banner for `progress_cnt` of `limit`, on the evacuate or explore line the room shows.
    @staticmethod
    def _maze_progress_push_kwargs(floor_id: int, room_num: int, progress_cnt: int, limit: int) -> dict:
        kind = maze_tables.PROGRESS_BANNERS.get((floor_id, room_num), "evacuate")
        if kind == "explore":
            return {"evacuate_cnt": 0, "evacuate_cnt_limit": 0,
                    "explore_cnt": progress_cnt, "explore_cnt_limit": limit}
        return {"evacuate_cnt": progress_cnt, "evacuate_cnt_limit": limit,
                "explore_cnt": 0, "explore_cnt_limit": 0}

    # Sends the maze banner's counts and limits of evacuating and exploring.
    def _push_update_maze_data(self, evacuate_cnt: int = 0, explore_cnt: int = 0,
                                evacuate_cnt_limit: int = 0, explore_cnt_limit: int = 0) -> None:
        try:
            self._fight.push("gs2c_update_maze_data", {
                "evacuate_cnt": evacuate_cnt,
                "explore_cnt": explore_cnt,
                "evacuate_cnt_limit": evacuate_cnt_limit,
                "explore_cnt_limit": explore_cnt_limit,
                })
            self._fight.log(f"[fs] pushed gs2c_update_maze_data "
                     f"(evacuate={evacuate_cnt}/{evacuate_cnt_limit}, "
                     f"explore={explore_cnt}/{explore_cnt_limit})")
        except Exception as e:
            self._fight.log(f"[fs] push update_maze_data failed: {e}")

    # Loads maze room `conceptual_room_num` into the floor's one real slot room and sends the player there.
    # A random reload door is used so the scene starts afresh. The session then stands in the slot room.
    def _maze_enter_conceptual(self, floor_id: int, conceptual_room_num: int, floor_idx: int) -> None:
        slot = maze_tables.SLOT_ROOMS.get(floor_id)
        sc = maze_tables.SCENES.get((floor_id, conceptual_room_num))
        if slot is None or sc is None:
            self._fight.log(f"[fs] _maze_enter_conceptual: no MAZE_SCENE / slot for "
                     f"(floor={floor_id}, conceptual={conceptual_room_num})")
            return
        room_info = {
            "room_num": slot, "room_id": sc["scene_id"], "status": 0,
            "pack_custom_info": "", "pack_special_status": "",
            "random_room": False, "random_room_connect": [], "lock_list": [],
            "maze_room": True,
            "maze_room_connect": maze_tables.slot_doors(floor_id, conceptual_room_num),
            "room_tp_open": True, "maze_room_status": 0, "maze_room_group_id": 0,
        }
        reload_dir = random.choice(sc["loop"]) if sc.get("loop") else 1
        if self._fight.account_id:
            gate_session = self._fight._gate_session()
            if gate_session is not None:
                gate_session.fight_link.push_room_info(room_info)
                gate_session.fight_link.push_tp_room(floors.tp_room_body(story_ch1.TOWER_ID, floor_idx, slot, reload_dir))
                self._fight.log(f"[fs] maze -> conceptual room {conceptual_room_num} "
                         f"(scene {sc['scene_id']}) loaded into slot room_num "
                         f"{slot} (reload src_tp_dir={reload_dir})")
            else:
                self._fight.log(f"[fs] WARNING: maze conceptual-room swap -- no live gate "
                         f"session, refresh_roominfo + gs2c_tp_room DROPPED "
                         f"(slot {slot}, conceptual {conceptual_room_num})")
            self._arm_tp_transition()
        self._fight.current_floor_id = floor_id
        self._fight.current_room_num = slot
        self._fight._maze_conceptual_room = conceptual_room_num
        self._fight._tp_points_created = set()
        self._fight._tp_points_to_reveal = []
        self._fight.fight_end_seen = False

    # The maze room the player is in: the one loaded into the slot room, or the current room when none is loaded.
    def _maze_ref_room_num(self) -> int:
        if (self._fight._maze_conceptual_room is not None
                and self._fight.current_room_num == maze_tables.SLOT_ROOMS.get(self._fight.current_floor_id)):
            return self._fight._maze_conceptual_room
        return self._fight.current_room_num

    # Sends the player back into the same maze room through one of its self-loop doors, which restarts the room.
    def _maze_reload_self(self, floor_id: int, room_num: int, floor_idx: int) -> None:
        dirs = maze_tables.SELF_LOOP_DOORS.get((floor_id, room_num))
        src_tp_dir = random.choice(dirs) if dirs else 1
        if self._fight.account_id:
            tp_room_payload = floors.tp_room_body(story_ch1.TOWER_ID, floor_idx, room_num, src_tp_dir)
            gate_session = self._fight._gate_session()
            if gate_session is not None:
                gate_session.fight_link.push_tp_room(tp_room_payload)
                self._fight.log(f"[fs] maze self-loop reload -- pushed gs2c_tp_room "
                         f"directly (floor_idx={floor_idx}, room_num={room_num}, "
                         f"src_tp_dir={src_tp_dir})")
            else:
                self._fight.log(f"[fs] WARNING: maze self-loop reload -- no live gate "
                         f"session, gs2c_tp_room DROPPED (floor_idx={floor_idx}, "
                         f"room_num={room_num}, src_tp_dir={src_tp_dir})")
            self._arm_tp_transition()
        self._fight._tp_points_created = set()
        self._fight._tp_points_to_reveal = []

    # Moves the player to the maze room behind the door taken, and counts the room they left as cleared.
    # Floor 1011's rooms are loaded into its slot room, the others are real rooms.
    def _maze_advance_to_room(self, floor_id: int, origin_room_num: int, target_room_num: int,
                               src_tp_dir: int, floor_idx: int) -> None:
        if floor_id == 1011:
            self._maze_enter_conceptual(floor_id, target_room_num, floor_idx)
        else:
            if self._fight.account_id:
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    gate_session.fight_link.push_tp_room(
                        floors.tp_room_body(story_ch1.TOWER_ID, floor_idx, target_room_num, src_tp_dir))
                    self._fight.log(f"[fs] maze advance (native) -- pushed gs2c_tp_room "
                             f"(floor_idx={floor_idx}, room_num={target_room_num}, "
                             f"src_tp_dir={src_tp_dir})")
                else:
                    self._fight.log(f"[fs] WARNING: maze advance -- no live gate session, "
                             f"gs2c_tp_room DROPPED (room_num={target_room_num})")
                self._arm_tp_transition()
            self._fight.current_floor_id = floor_id
            self._fight.current_room_num = target_room_num
            self._fight._maze_conceptual_room = None
            self._fight._tp_points_created = set()
            self._fight._tp_points_to_reveal = []
            self._fight.fight_end_seen = (floor_id, target_room_num) in self._fight._cleared_rooms
        self._fight.wave_kill_count = 0
        if floor_id not in (1015, 102301):
            self._fight._maze_evacuate_cnt = 0
            self._fight._maze_explore_cnt = 0
        self._fight._cleared_rooms.add((floor_id, origin_room_num))
        if self._fight.account_id:
            state_store.mark_room_cleared(self._fight.account_id, floor_id, origin_room_num)
            self._fight.run_audit._audit("room_cleared", floor_id=floor_id, room_num=origin_room_num)

    # Sends the player to the punishment room of a maze room after a wrong pick, and remembers where to return.
    # A room that is replayed has its saved state wiped first, so its ambush starts again.
    def _maze_send_to_punishment_room(self, floor_id: int, maze_room_num: int, floor_idx: int) -> None:
        punishment_room_num = maze_tables.PUNISHMENT_ROOMS.get((floor_id, maze_room_num))
        if punishment_room_num is None:
            self._fight.log(f"[fs] _maze_send_to_punishment_room: no punishment room "
                     f"configured for (floor_id={floor_id}, room_num={maze_room_num})")
            return
        if floor_id == 1011:
            self._maze_enter_conceptual(floor_id, punishment_room_num, floor_idx)
            return
        src_tp_dir = maze_tables.PUNISHMENT_DOORS.get((floor_id, maze_room_num))
        if src_tp_dir is None:
            self._fight.log(f"[fs] _maze_send_to_punishment_room: no MAZE_PUNISHMENT_SRC_DIR "
                     f"for (floor_id={floor_id}, room_num={maze_room_num})")
            return
        self._fight._maze_punishment_return = maze_room_num
        self._forget_maze_room_state((floor_id, maze_room_num))
        punishment_key = (floor_id, punishment_room_num)
        if punishment_key in maze_tables.REPLAYED_ROOMS:
            self._wipe_replayed_punishment_room(punishment_key)
        if self._fight.account_id:
            self._push_punishment_tp_room(floor_idx, punishment_room_num, src_tp_dir)
            self._arm_tp_transition()
        self._fight.current_floor_id = floor_id
        self._fight.current_room_num = punishment_room_num
        self._fight._tp_points_created = set()
        self._fight._tp_points_to_reveal = []
        self._fight.fight_end_seen = (floor_id, punishment_room_num) in self._fight._cleared_rooms

    # Forgets what the maze room `room_key` kept: the NPCs talked to, its functional NPCs, its clear mark and the doors made.
    def _forget_maze_room_state(self, room_key: tuple) -> None:
        self._fight._interacted_npc_ids = {t for t in self._fight._interacted_npc_ids
                                    if (t[0], t[1]) != room_key}
        self._fight._room_func_npcs.pop(room_key, None)
        self._fight._cleared_rooms.discard(room_key)
        self._fight._tp_points_created = set()
        self._fight._tp_points_to_reveal = []

    # Wipes the saved state of a punishment room that is played again, and pushes it to the gate clean so its ambush re-arms.
    # `punishment_key` is the floor and room of the punishment room.
    def _wipe_replayed_punishment_room(self, punishment_key: tuple) -> None:
        floor_id, punishment_room_num = punishment_key
        self._fight.room_sync_vars.pop(punishment_key, None)
        self._fight._forever_vars.pop(punishment_key, None)
        self._fight._cleared_rooms.discard(punishment_key)
        if self._fight.account_id:
            try:
                state_store.forget_room_scene_vars(
                    self._fight.account_id, floor_id, punishment_room_num)
                state_store.unmark_rooms_cleared(self._fight.account_id, [punishment_key])
            except Exception as e:
                self._fight.log(f"[fs] punishment-room state wipe failed: {e}")
        gate_session = self._fight._gate_session()
        if gate_session is not None and punishment_room_num in maze_tables.CHAPTER_2_ROOMS:
            room_config = maze_tables.CHAPTER_2_ROOMS[punishment_room_num]
            gate_session.fight_link.push_room_info({
                "room_num": punishment_room_num, "room_id": room_config["room_id"],
                "status": 0, "pack_custom_info": "", "pack_special_status": "",
                "random_room": False, "random_room_connect": [], "lock_list": [],
                "maze_room": True,
                "maze_room_connect": self._f3_punishment_connect(),
                "room_tp_open": False, "maze_room_status": 0,
                "maze_room_group_id": 0,
            })
            self._fight.log(f"[fs] punishment room {punishment_key} -- wiped replay state + "
                     f"re-pushed clean RoomInfo (ambush re-arms)")

    # Tells the gate the player went through door `src_tp_dir` into the punishment room.
    # A missing gate session drops it, logged.
    def _push_punishment_tp_room(self, floor_idx: int, punishment_room_num: int, src_tp_dir: int) -> None:
        gate_session = self._fight._gate_session()
        if gate_session is not None:
            gate_session.fight_link.push_tp_room(
                floors.tp_room_body(story_ch1.TOWER_ID, floor_idx, punishment_room_num, src_tp_dir))
            self._fight.log(f"[fs] maze wrong-pick (native) -- pushed gs2c_tp_room to "
                     f"punishment room (floor_idx={floor_idx}, "
                     f"room_num={punishment_room_num}, src_tp_dir={src_tp_dir})")
        else:
            self._fight.log(f"[fs] WARNING: maze wrong-pick -- no live gate session, "
                     f"gs2c_tp_room to punishment room DROPPED "
                     f"(room_num={punishment_room_num})")

    # Leaves a completed maze room through its finish door, to the room beyond it.
    # The room is cleared, the pass status is sent and the stage the maze ends on, if any, becomes the node.
    def _execute_maze_complete_transition(self) -> None:
        origin_floor_id = self._fight.current_floor_id
        origin_room_num = self._fight.current_room_num
        src_tp_dir = maze_tables.FINISH_DOORS.get((origin_floor_id, origin_room_num), 3)
        origin_floor_idx = floors.floor_index(story_ch1.FLOOR_ORDER, origin_floor_id)

        if self._fight.account_id and origin_room_num is not None:
            self._push_maze_complete_tp_room(origin_floor_idx, origin_room_num, src_tp_dir)
            self._arm_tp_transition()

        target = self._resolve_tp_target(src_tp_dir)
        if not target:
            self._fight.log(f"[fs] maze-complete -- _resolve_tp_target({src_tp_dir}) "
                     f"unexpectedly failed to resolve from floor={origin_floor_id} "
                     f"room_num={origin_room_num}; our own room-state tracking will "
                     f"be stale, but the gs2c_tp_room signal above was still sent")
            return

        target_map_id, target_room_num, target_room_id = target
        self._fight.log(f"[fs] maze-complete resolved: floor={origin_floor_id} "
                 f"room_num={origin_room_num} src_tp_dir={src_tp_dir} -> "
                 f"floor={target_map_id} room_num={target_room_num} "
                 f"(room_id={target_room_id})")
        self._enter_room_beyond_maze(target_map_id, target_room_num, target_room_id)
        self._complete_maze_room(origin_floor_id, origin_room_num)

    # Tells the gate the player left the maze room through door `src_tp_dir`; a missing gate session drops it, logged.
    def _push_maze_complete_tp_room(self, floor_idx: int, room_num: int, src_tp_dir: int) -> None:
        tp_room_payload = floors.tp_room_body(story_ch1.TOWER_ID, floor_idx, room_num, src_tp_dir)
        gate_session = self._fight._gate_session()
        if gate_session is not None:
            gate_session.fight_link.push_tp_room(tp_room_payload)
            self._fight.log(f"[fs] maze-complete -- pushed gs2c_tp_room directly "
                     f"(floor_idx={floor_idx}, room_num={room_num}, "
                     f"src_tp_dir={src_tp_dir})")
        else:
            self._fight.log(f"[fs] WARNING: maze-complete -- no live gate session, "
                     f"gs2c_tp_room DROPPED (floor_idx={floor_idx}, "
                     f"room_num={room_num}, src_tp_dir={src_tp_dir})")

    # Makes the room beyond the maze the current room, with its doors to be made again and the maze counts back to zero.
    # `room_id` is the room whose chest waits.
    def _enter_room_beyond_maze(self, floor_id: int, room_num: int, room_id: int) -> None:
        self._fight.current_floor_id = floor_id
        self._fight.current_room_num = room_num
        self._fight._tp_points_created = set()
        self._fight._tp_points_to_reveal = []
        self._fight.fight_end_seen = (floor_id, room_num) in self._fight._cleared_rooms
        self._fight.wave_kill_count = 0
        self._fight._maze_evacuate_cnt = 0
        self._fight._maze_explore_cnt = 0

    # Clears the maze room that was left: it is saved and audited, passed, and the stage the maze ends on becomes the node.
    def _complete_maze_room(self, origin_floor_id: int, origin_room_num: int) -> None:
        self._fight._cleared_rooms.add((origin_floor_id, origin_room_num))
        if self._fight.account_id:
            state_store.mark_room_cleared(self._fight.account_id, origin_floor_id, origin_room_num)
            self._fight.run_audit._audit("room_cleared", floor_id=origin_floor_id, room_num=origin_room_num)
        self._push_room_pass_status(1)
        new_node_id = maze_tables.STAGE_ON_FINISH.get((origin_floor_id, origin_room_num))
        if new_node_id and self._fight.account_id:
            gate_session = self._fight._gate_session()
            if gate_session is not None:
                gate_session.moves.move_to(new_node_id)
                self._fight.log(f"[fs] maze-complete -- pushed node transition to "
                         f"node_id={new_node_id} directly")
            else:
                self._fight.log(f"[fs] WARNING: maze-complete -- no live gate session, "
                         f"node transition to node_id={new_node_id} DROPPED")
        self._fight._pending_maze_completion = (origin_floor_id, origin_room_num)
        self._fight.task_banner._advance_battle_task_if_needed()
