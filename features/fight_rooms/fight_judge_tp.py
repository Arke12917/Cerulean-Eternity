# The door judgement of a fight: the hero stands in a door area and the room changes, or the maze answers.

from typing import Optional
import time

from features.story_data import chapter1 as story_ch1, chapter2 as story_ch2
from features.story_mazes import data as maze_tables
from features.fight_rooms import data as fight_rooms
from features.chapter_nodes import data as chapter_nodes
import state_store
from core import floors, seri
from features.brute_force import data as brute_data
from core.scene_router import STOP

from features.fight_rooms.fight_next_room import NextRoom
from features.fight_rooms.fight_end_calls import FightEndCalls
from core.router import Router
from core.scene_router import SceneCall


# The door calls of one fight connection.
class DoorCalls(NextRoom, FightEndCalls):
    # `fight` is the fight session whose door calls these are.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to
        self._buddy_teach_floors_pushed: set = set()    # the character tutorial floors the gate was told are cleared, so each is told once; none at the start

    # Tells `router` which messages this feature answers.
    def register(self, router: Router) -> None:
        router.add("c2gs_tp_next_room", self._on_tp_next_room)
        router.add("c2gs_tp_next_room_by_map", self._on_tp_next_room)

    # Scene call judge_tp: the hero stands in a door area, so the room changes.
    # A side story machine may take the call, a door in transit is ignored, and a maze door is judged right or wrong.
    # `call` is the scene call, with its method name and its packed arguments in the request body.
    def _scene_judge_tp(self, call: SceneCall):
        method = call.method
        body = call.request.body
        if method == "judge_tp":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                self._fight.log(f"[fs] judge_tp REAL pack_args decoded: {decoded_args}")
                area_key = decoded_args[0] if decoded_args else None
                if area_key is not None:
                    try:
                        self._fight.scene_state._finish_event(fight_rooms.FINISH_ENTER_ROOM, area_key)
                    except Exception as e:
                        self._fight.log(f"[fs] derived finish-condition check failed "
                                 f"(judge_tp handling still proceeds): {e}")
                _ssm_j = self._fight.stage_machine._ss_machine()
                if _ssm_j is not None and _ssm_j.on_judge_tp(area_key):
                    return STOP
                if self._fight._tp_transition_in_flight:
                    _since = self._fight._tp_transition_in_flight_since
                    if (_since is not None
                            and time.time() - _since >= self._fight.TP_INFLIGHT_TIMEOUT_SECONDS):
                        self._fight.log(f"[fs] judge_tp area={area_key!r} -- in-flight guard has "
                                 f"been set {time.time() - _since:.0f}s with no c2gs_scene_"
                                 f"ready; the client never completed that transition. "
                                 f"Self-clearing so this TP can be tried (was a hard "
                                 f"softlock before this safety-clear).")
                        self._fight._tp_transition_in_flight = False
                        self._fight._tp_transition_in_flight_since = None
                    else:
                        self._fight.log(f"[fs] judge_tp area={area_key!r} -- IGNORED, a transition is "
                                 f"already in flight (no c2gs_scene_ready confirming arrival yet)")
                        return STOP
                _maze_ref = self._fight.transitions._maze_ref_room_num()
                if ((self._fight.current_floor_id, _maze_ref) in maze_tables.CORRECT_DOORS
                      and isinstance(area_key, str) and area_key.startswith("tp")
                      and area_key[2:].isdigit()
                      and ((self._fight.current_floor_id, _maze_ref)
                           not in maze_tables.FIGHT_PICK_ROOMS
                           or self._fight.fight_end_seen)):
                    return self._judge_maze_door(_maze_ref, area_key)
                elif isinstance(area_key, str) and area_key.startswith("tp") and area_key[2:].isdigit():
                    return self._judge_walk_through(area_key)
                else:
                    self._fight.log(f"[fs] judge_tp area_key {area_key!r} doesn't match the "
                             f"expected 'tp<N>' pattern -- not acting on it")
            except Exception as e:
                self._fight.log(f"[fs] judge_tp handling failed: {e}")

    # The hero steps into the door `area_key` (a tp<N> area) of an ordinary room: finds its room and, when the way is open, goes.
    # Doors that are locked, not yet earned or backward into the last node are ignored, as the game's own client would.
    def _judge_walk_through(self, area_key):
        src_tp_dir = int(area_key[2:])
        if self._is_backward_exit(area_key, src_tp_dir):
            return STOP
        if self._fight.current_point_id in brute_data.STAGES:
            self._fight.transitions._handle_infinite_floor_tp(src_tp_dir)
            return STOP
        origin_floor_id = self._fight.current_floor_id
        origin_room_num = self._fight.current_room_num
        origin_floor_idx = floors.floor_index(story_ch1.FLOOR_ORDER, origin_floor_id)
        if self._is_premature_maze_tp(area_key, origin_floor_id):
            return STOP
        maze_room = self._fight._maze_conceptual_room
        maze_exit = self._maze_exit(origin_floor_id, origin_room_num, origin_floor_idx, src_tp_dir)
        if maze_exit is None:
            return STOP
        src_tp_dir, maze_target = maze_exit
        target = maze_target or self._fight.transitions._resolve_tp_target(src_tp_dir)
        edge_locked = maze_target is None and self._is_edge_locked(origin_floor_id, origin_room_num, target)
        if self._refuse_door(area_key, src_tp_dir, origin_floor_id, origin_room_num, target, edge_locked):
            return
        self._judge_enter_room(maze_room, area_key, origin_floor_id, origin_floor_idx, origin_room_num, src_tp_dir, target)

    # Whether the door leads backward into the previous node, which chapter 3 ignores; logs it when so.
    # `area_key` is the door area and `src_tp_dir` its direction number.
    def _is_backward_exit(self, area_key: str, src_tp_dir: int) -> bool:
        no_backward = self._fight._ch3_no_backward_tp
        if not (no_backward is not None
                and no_backward[0] == (self._fight.current_floor_id, self._fight.current_room_num)
                and no_backward[1] is not None):
            return False
        connections = (fight_rooms.MAP_CONNECT.get(self._fight.current_floor_id, {})
                       .get(self._fight.current_room_num) or {}).get("connections", {})
        target_room = (connections.get(src_tp_dir) or {}).get("target_room_num")
        target_logic = ((fight_rooms.MAP_CONNECT.get(self._fight.current_floor_id, {})
                         .get(target_room) or {}).get("logic_num"))
        if target_logic is None or target_logic >= no_backward[1]:
            return False
        self._fight.log(f"[fs] judge_tp area={area_key!r} -- IGNORED, "
                 f"backward exit into the previous node "
                 f"(-> room {target_room}/logic {target_logic}); not pushing "
                 f"gs2c_tp_room")
        return True

    # Whether the door was taken in a maze room whose fight is not over and that has a follow-up; logs it when so.
    # `area_key` is the door area and `floor_id` the floor the hero is on.
    def _is_premature_maze_tp(self, area_key: str, floor_id: int) -> bool:
        maze_room = self._fight._maze_conceptual_room
        if (maze_room is not None and not self._fight.fight_end_seen
                and isinstance((maze_tables.SCENES.get((floor_id, maze_room)) or {})
                               .get("on_done"), tuple)):
            self._fight.log(f"[fs] judge_tp -- premature tp {area_key!r} in "
                     f"uncleared maze conceptual room {maze_room} "
                     f"(floor={floor_id}) -- ignored")
            return True
        return False

    # Where a cleared maze room leads: a scene swap (done here, None answered), a named room, or the room's native exit.
    # Answers (door direction, target (floor, room, logic number) or None for an ordinary door).
    # `src_tp_dir` is the direction asked, which a named or native exit replaces.
    def _maze_exit(self, floor_id: int, room_num: int, floor_idx: int, src_tp_dir: int) -> Optional[tuple]:
        maze_room = self._fight._maze_conceptual_room
        target = None
        if maze_room is not None and self._fight.fight_end_seen:
            done = (maze_tables.SCENES.get((floor_id, maze_room)) or {}).get("on_done")
            if isinstance(done, tuple) and done[0] == "swap":
                self._fight.log(f"[fs] judge_tp -- maze conceptual room {maze_room} "
                         f"cleared, scene-swapping slot to conceptual "
                         f"{done[1]}")
                self._fight.transitions._maze_enter_conceptual(floor_id, done[1], floor_idx)
                return None
            if isinstance(done, tuple) and done[0] == "room":
                src_tp_dir = done[2]
                done_room = done[1]
                done_row = fight_rooms.MAP_CONNECT.get(floor_id, {}).get(done_room)
                if done_row is not None:
                    target = (floor_id, done_room, done_row["logic_num"])
                else:
                    self._fight.log(f"[fs] judge_tp -- maze on_done ('room', "
                             f"{done_room}, {src_tp_dir}) but room_num {done_room} "
                             f"not in CHAPTER1_MAP_CONNECT[{floor_id}] "
                             f"-- cannot resolve target")
        if target is None:
            native = maze_tables.NATIVE_EXITS.get((floor_id, room_num))
            if native is not None and self._fight.fight_end_seen:
                native_room, native_room_id, native_dir = native
                if (floor_id, room_num) == (102301, 13) and self._fight._maze_punishment_return:
                    native_room = self._fight._maze_punishment_return
                    native_room_id = {5: 102305, 11: 102306, 12: 102307}.get(native_room, native_room_id)
                src_tp_dir = native_dir
                target = (floor_id, native_room, native_room_id)
                self._fight.log(f"[fs] judge_tp -- native maze exit "
                         f"({floor_id}, {room_num}) -> room "
                         f"{native_room} (src_tp_dir {native_dir})")
        return src_tp_dir, target

    # Whether the gate says the edge from this room to the `target` room is locked now; a failing check counts as unlocked.
    # `target` is the (floor, room, logic number) the door leads to, or None when it leads nowhere.
    def _is_edge_locked(self, floor_id: int, room_num: int, target: Optional[tuple]) -> bool:
        if not (target and self._fight.account_id):
            return False
        target_room_num = target[1]
        gate = self._fight._gate_session()
        if gate is None:
            return False
        try:
            if floor_id in story_ch2.STORY.floor_order:
                return gate.towers.ch2_door_locked_now(floor_id, room_num, target_room_num)
            return gate.towers.ch1_door_locked_now(floor_id, room_num, target_room_num)
        except Exception as e:
            self._fight.log(f"[fs] judge_tp lock check failed "
                     f"(treating edge as unlocked): {e}")
            return False

    # Logs why a door does nothing and answers True; answers False when the door may be taken.
    # The door is refused when it leads nowhere, is locked now, or its room has not ended its fight or met its exit gate.
    def _refuse_door(self, area_key: str, src_tp_dir: int, origin_floor_id: int, origin_room_num: int, target: Optional[tuple], edge_locked: bool) -> bool:
        if not target:
            self._fight.log(f"[fs] judge_tp area={area_key!r} src_tp_dir={src_tp_dir} "
                     f"-- could not resolve a real target from floor "
                     f"{origin_floor_id} room_num={origin_room_num} (no matching "
                     f"connection/end_dir) -- ignoring, no gs2c_tp_room pushed "
                     f"(a decoy/unconfigured trigger area, not a real connection)")
            return True
        if edge_locked:
            self._fight.log(f"[fs] judge_tp area={area_key!r} src_tp_dir={src_tp_dir} "
                     f"-- real connection from floor {origin_floor_id} "
                     f"room_num={origin_room_num} to room_num={target[1]} is "
                     f"CURRENTLY LOCKED (gate's own lock_list state) -- ignoring, "
                     f"no gs2c_tp_room pushed, no state change (a per-tick physical "
                     f"trigger hit near a locked shortcut, not a real client-side "
                     f"transition -- the real client silently blocks this too)")
            return True
        if not self._fight.fight_end_seen or self._fight.transitions._room_tp_gate_unmet(origin_floor_id, origin_room_num):
            gate_unmet = self._fight.transitions._room_tp_gate_unmet(origin_floor_id, origin_room_num)
            if gate_unmet:
                self._fight.log(f"[fs] judge_tp area={area_key!r} src_tp_dir={src_tp_dir} "
                         f"-- origin room (floor={origin_floor_id}, "
                         f"room_num={origin_room_num}) is durably cleared but its own "
                         f"exit-TP gate var(s) {gate_unmet} aren't satisfied "
                         f"yet -- NOT pushing gs2c_tp_room (same reasoning as the "
                         f"fight_end_seen case: a real encounter is still pending)")
            else:
                self._fight.log(f"[fs] judge_tp area={area_key!r} src_tp_dir={src_tp_dir} "
                         f"-- origin room (floor={origin_floor_id}, "
                         f"room_num={origin_room_num}) hasn't reported its own real "
                         f"fight_end yet -- NOT pushing gs2c_tp_room (tower.lua's real "
                         f"_check_enter_room would reject M:enter_room anyway, but only "
                         f"AFTER the client's fade-to-black already started -- pushing "
                         f"would strand the client, not safely no-op)")
            return True
        return False

    # Changes room through the door `area_key`: the gate and the scene are told, and the node exit the door settles is booked.
    # The room the fight tracks becomes the target, and a punishment room's exit also completes the maze.
    def _judge_enter_room(self, maze_room: Optional[int], area_key: str, origin_floor_id: int, origin_floor_idx: int, origin_room_num: int, src_tp_dir: int, target: tuple) -> None:
        self._fight.transitions._push_create_tp_point(area_key, src_tp_dir)
        if self._fight.account_id and origin_room_num is not None:
            self._push_tp_room_to_gate(area_key, origin_floor_idx, origin_room_num, src_tp_dir)
            self._fight.transitions._arm_tp_transition()
        self._book_node_settle(origin_floor_id, origin_room_num, src_tp_dir)
        target_map_id, target_room_num, target_room_id = target
        self._fight.log(f"[fs] judge_tp resolved: floor={origin_floor_id} "
                 f"room_num={origin_room_num} src_tp_dir={src_tp_dir} -> "
                 f"floor={target_map_id} room_num={target_room_num} "
                 f"(room_id={target_room_id})")
        self._track_room(target_map_id, target_room_num)
        try:
            self._fight.node_exits._maybe_advance_node("ch1")
        except Exception as e:
            self._fight.log(f"[fs] _maybe_advance_node(ch1) "
                     f"(judge_tp) failed: {e}")
        self._fight.task_banner._advance_battle_task_if_needed()
        self._complete_punishment_exit(maze_room, origin_floor_id, origin_room_num)

    # Tells the gate which door the hero took, so that it moves its own room tracking; a missing gate session drops it, logged.
    # `area_key` is the door area, `floor_idx` and `room_num` the room left and `src_tp_dir` the door's direction.
    def _push_tp_room_to_gate(self, area_key: str, floor_idx: int, room_num: int, src_tp_dir: int) -> None:
        tp_room_payload = floors.tp_room_body(story_ch1.TOWER_ID, floor_idx, room_num, src_tp_dir)
        gate_session = self._fight._gate_session()
        if gate_session is not None:
            gate_session.fight_link.push_tp_room(tp_room_payload)
            self._fight.log(f"[fs] judge_tp area={area_key!r} -- pushed "
                     f"gs2c_tp_room directly (floor_idx={floor_idx}, "
                     f"room_num={room_num}, src_tp_dir={src_tp_dir})")
        else:
            self._fight.log(f"[fs] WARNING: judge_tp area={area_key!r} -- no "
                     f"live gate session, gs2c_tp_room DROPPED "
                     f"(floor_idx={floor_idx}, "
                     f"room_num={room_num}, src_tp_dir={src_tp_dir})")

    # Books the node exit that taking this door settles, if there is one: remembers the door and hands the exit to its chapter.
    # A failure is logged and does not stop the room change. The arguments are the floor, room and direction of the door.
    def _book_node_settle(self, floor_id: int, room_num: int, src_tp_dir: int) -> None:
        try:
            settle = chapter_nodes.NODE_SETTLE_ON_TP.get(
                (floor_id, room_num, src_tp_dir))
            if settle is not None:
                self._fight._tp_settle_hint = {
                    "floor_id": floor_id,
                    "room_num": room_num,
                    "tp_dir": src_tp_dir,
                    "ts": time.time(),
                }
                if self._fight.account_id:
                    if settle["chapter"] == "ch2":
                        self._fight.node_exits._handle_ch2_node_exit(settle)
                    elif settle["chapter"] == "ch3":
                        self._fight.node_exits._handle_ch3_node_exit(settle)
                    else:
                        self._fight.node_exits._handle_node_exit_bookkeeping(
                            {**settle, "via": "judge_tp"})
        except Exception as e:
            self._fight.log(f"[fs] NODE_SETTLE_ON_TP bookkeeping failed "
                     f"(transition still proceeds): {e}")

    # Leaving a punishment pick room counts as clearing the maze room: it is saved and audited, the node moves on.
    # The maze completion is queued for the landing. `maze_room` is the maze room loaded into the slot, or None.
    def _complete_punishment_exit(self, maze_room: Optional[int], origin_floor_id: int, origin_room_num: int) -> None:
        maze_key = maze_tables.PICK_ROOM_OF_PUNISHMENT.get(
            (origin_floor_id,
             maze_room if maze_room is not None else origin_room_num))
        if maze_key and maze_tables.PUNISHMENT_COUNTS.get(maze_key, True):
            self._fight._cleared_rooms.add(maze_key)
            if self._fight.account_id:
                state_store.mark_room_cleared(
                    self._fight.account_id, maze_key[0], maze_key[1])
                self._fight.run_audit._audit("room_cleared",
                            floor_id=maze_key[0], room_num=maze_key[1])
            new_node_id = maze_tables.STAGE_ON_FINISH.get(maze_key)
            if new_node_id and self._fight.account_id:
                self._move_gate_to_node(new_node_id)
            self._fight._pending_maze_completion = maze_key
            self._fight.log(f"[fs] punishment-room exit resolved -- queued "
                     f"maze completion for {maze_key} (task complete + "
                     f"wall unlock, deferred to landing)")

    # Moves the gate's chapter to the node a punishment room leads to; a missing gate session drops it, logged.
    def _move_gate_to_node(self, new_node_id: int) -> None:
        gate_session = self._fight._gate_session()
        if gate_session is not None:
            gate_session.moves.move_to(new_node_id)
            self._fight.log(f"[fs] punishment-room exit -- pushed node "
                     f"transition to node_id={new_node_id} directly")
        else:
            self._fight.log(f"[fs] WARNING: punishment-room exit -- no "
                     f"live gate session, node transition to "
                     f"node_id={new_node_id} DROPPED")

    # The hero steps into a door of a maze room that has a right answer: a right door counts as progress, a wrong one is punished.
    # `area_key` is the door's area name, `_maze_ref` the number of the room the maze counts this room as.
    def _judge_maze_door(self, _maze_ref, area_key) -> None:
        correct_answer = maze_tables.CORRECT_DOORS[
            (self._fight.current_floor_id, _maze_ref)]
        origin_floor_id = self._fight.current_floor_id
        origin_room_num = _maze_ref
        origin_floor_idx = floors.floor_index(story_ch1.FLOOR_ORDER, origin_floor_id)
        if area_key == correct_answer:
            self._maze_right_pick(area_key, origin_floor_id, origin_floor_idx, origin_room_num)
        else:
            self._maze_wrong_pick(area_key, correct_answer, origin_floor_id, origin_floor_idx, origin_room_num)

    # A wrong door of a maze room: resets the progress, then loads the room again or sends the hero to the punishment room.
    def _maze_wrong_pick(self, area_key: str, correct_answer: str, origin_floor_id: int, origin_floor_idx: int, origin_room_num: int) -> None:
        self._fight._maze_explore_cnt = getattr(self._fight, "_maze_explore_cnt", 0) + 1
        if origin_floor_id != 102301:
            self._fight._maze_evacuate_cnt = 0
            self._fight.run_audit._audit("maze_progress", {"cnt": 0},
                        floor_id=origin_floor_id, room_num=origin_room_num)
        if ((origin_floor_id, origin_room_num) not in maze_tables.PUNISHMENT_ROOMS
                and (origin_floor_id, origin_room_num) in maze_tables.SCENES):
            self._fight.log(f"[fs] judge_tp MAZE WRONG pick area={area_key!r} "
                     f"(correct is {correct_answer!r}) -- no punishment "
                     f"room charted for ({origin_floor_id}, "
                     f"{origin_room_num}); self-loop reload")
            self._fight.transitions._maze_enter_conceptual(origin_floor_id, origin_room_num,
                                         origin_floor_idx)
        else:
            wrong_pick_story = maze_tables.WRONG_PICK_STORIES.get(
                (origin_floor_id, origin_room_num))
            self._fight.log(f"[fs] judge_tp MAZE WRONG pick area={area_key!r} "
                     f"(correct is {correct_answer!r}) -- evacuate_cnt reset to 0, "
                     f"explore_cnt now {self._fight._maze_explore_cnt} (internal only, not "
                     f"pushed) -- play_story={wrong_pick_story} + sending to "
                     f"punishment room")
            self._fight.transitions._push_update_maze_data(
                **self._fight.transitions._maze_progress_push_kwargs(
                    origin_floor_id, origin_room_num,
                    self._fight._maze_evacuate_cnt,
                    maze_tables.PROGRESS_LIMITS.get(
                        (origin_floor_id, origin_room_num), maze_tables.LIBRARY_PICKS)))
            if wrong_pick_story is not None:
                self._fight.scene_sync._push_play_story(wrong_pick_story)
            self._fight.transitions._maze_send_to_punishment_room(origin_floor_id, origin_room_num,
                                                origin_floor_idx)

    # A right door of a maze room: counts the progress, then moves along the trail, finishes the maze or loads the room again.
    def _maze_right_pick(self, area_key: str, origin_floor_id: int, origin_floor_idx: int, origin_room_num: int) -> None:
        self._fight._maze_evacuate_cnt = getattr(self._fight, "_maze_evacuate_cnt", 0) + 1
        self._fight.run_audit._audit("maze_progress", {"cnt": self._fight._maze_evacuate_cnt},
                    floor_id=origin_floor_id, room_num=origin_room_num)
        progress_limit = maze_tables.PROGRESS_LIMITS.get(
            (origin_floor_id, origin_room_num), maze_tables.LIBRARY_PICKS)
        self._fight.log(f"[fs] judge_tp MAZE CORRECT pick area={area_key!r} -- "
                 f"evacuate_cnt now {self._fight._maze_evacuate_cnt}/"
                 f"{progress_limit}")
        if (origin_floor_id, origin_room_num) in maze_tables.PROGRESS_BANNERS:
            self._fight.transitions._push_update_maze_data(
                **self._fight.transitions._maze_progress_push_kwargs(
                    origin_floor_id, origin_room_num,
                    self._fight._maze_evacuate_cnt, progress_limit))
        advance_target = maze_tables.NEXT_ON_CORRECT.get(
            (origin_floor_id, origin_room_num))
        if advance_target is not None:
            target_room_num, adv_src_tp_dir = advance_target
            self._fight.log(f"[fs] judge_tp MAZE advancing trail -- "
                     f"room_num={origin_room_num} -> "
                     f"room_num={target_room_num} "
                     f"(src_tp_dir={adv_src_tp_dir})")
            self._fight.transitions._maze_advance_to_room(
                origin_floor_id, origin_room_num,
                target_room_num, adv_src_tp_dir, origin_floor_idx)
        elif self._fight._maze_evacuate_cnt >= progress_limit:
            self._fight.log(f"[fs] judge_tp MAZE evacuate_cnt reached limit "
                     f"({progress_limit}) -- triggering the real "
                     f"completion transition (src_tp_dir="
                     f"{maze_tables.FINISH_DOORS.get((origin_floor_id, origin_room_num), 3)})")
            self._fight.transitions._execute_maze_complete_transition()
        else:
            self._fight.transitions._maze_reload_self(origin_floor_id, origin_room_num,
                                    origin_floor_idx)
