# How a fight moves between rooms: where a door leads, the transition in flight and the endless mode's floors.

from typing import Optional
import time

from features.story_data import chapter1 as story_ch1
from features.fight_rooms import data as fight_rooms
from features.chapter_nodes import data as chapter_nodes
from features.room_scripts import index as room_index
from core import floors, seri
from features.brute_force import data as brute_data

from features.fight_rooms.fight_tp_points import TpPoints
from features.story_mazes.fight_maze import MazeTransitions
from core.router import Request
from core.router import Router


# The room transitions of one fight connection.
class RoomTransitions(TpPoints, MazeTransitions):
    _INFINITE_END_DIR = 1    # the exit door of an endless mode floor, the only door whose crossing advances the floor

    # `fight` is the fight session whose transitions these are.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to

    # Tells `router` which messages this feature answers.
    def register(self, router: Router) -> None:
        router.add("c2gs_unlock_next_room", self._on_unlock_next_room)

    # Where crossing door `src_tp_dir` of the current room leads, as (floor map, room number, room logic number), or None.
    # A floor's end door leads to the first room of the next floor of the chapter.
    def _resolve_tp_target(self, src_tp_dir: int) -> Optional[tuple]:
        if self._fight.current_floor_id is None or self._fight.current_room_num is None:
            return None
        floor_rooms = fight_rooms.MAP_CONNECT.get(self._fight.current_floor_id)
        if not floor_rooms:
            return None
        room = floor_rooms.get(self._fight.current_room_num)
        if not room:
            return None

        if room["end_dir"] and src_tp_dir == room["end_dir"]:
            next_map_id = story_ch1.NEXT_STORY_FLOOR.get(self._fight.current_floor_id)
            if next_map_id is None:
                next_map_id = chapter_nodes.CHAPTER2.next_floor.get(self._fight.current_floor_id)
            if next_map_id is None:
                next_map_id = chapter_nodes.CHAPTER3.next_floor.get(self._fight.current_floor_id)
            if next_map_id is None:
                return None
            next_floor_rooms = fight_rooms.MAP_CONNECT.get(next_map_id) or {}
            for room_num, r in next_floor_rooms.items():
                if r["start_dir"]:
                    return (next_map_id, room_num, r["logic_num"])
            return None

        conn = room["connections"].get(src_tp_dir)
        if not conn:
            return None
        target_room_num = conn["target_room_num"]
        target_room = floor_rooms.get(target_room_num)
        if not target_room:
            return None
        return (self._fight.current_floor_id, target_room_num, target_room["logic_num"])

    # Marks that a room transition was started, and when, so the same crossing is not reported again until the game finishes it.
    def _arm_tp_transition(self) -> None:
        self._fight._tp_transition_in_flight = True
        self._fight._tp_transition_in_flight_since = time.time()

    # The room's exit variables that are not set yet, so its exits stay shut; an empty list means they may open.
    # On chapter 1 a room with a monster area also needs its real wave killed.
    def _room_tp_gate_unmet(self, floor_id: int, room_num: int) -> list:
        if floor_id is None or room_num is None:
            return []
        _slid = self._fight.scene_state._current_scene_logic_id(floor_id, room_num)
        _vars = room_index.EXIT_VARIABLES.get(_slid) or ()
        if not _vars:
            return []
        _have = self._fight.room_sync_vars.get((floor_id, room_num)) or {}
        _needs_real_wave = (self._fight.run_audit._audit_scope() == "ch1"
                             and bool(room_index.ONCE_MONSTER_AREAS.get(_slid)))
        _real_wave_ok = None
        unmet = []
        for v in _vars:
            if not _have.get(v):
                unmet.append(v)
                continue
            if _needs_real_wave:
                if _real_wave_ok is None:
                    _real_wave_ok = (self._fight._replay_wave_kills.get((floor_id, room_num), 0)
                                      >= self._room_expected_wave_kills(floor_id, room_num))
                if not _real_wave_ok:
                    unmet.append(v)
        return unmet

    # How many waves of enemies the room needs killed before it is finished, 1 when its data does not say.
    # A chapter 2 or 3 node can give its own count for the room.
    def _room_expected_wave_kills(self, floor_id: Optional[int] = None, room_num: Optional[int] = None) -> int:
        if floor_id is None:
            floor_id = self._fight.current_floor_id
        if room_num is None:
            room_num = self._fight.current_room_num
        room_data = fight_rooms.MAP_CONNECT.get(floor_id, {}).get(room_num)
        room_logic_num = room_data["logic_num"] if room_data else None
        info = fight_rooms.ROOM_EVENTS.get(room_logic_num) if room_logic_num is not None else None
        _nid = self._fight._ch3_node_id or self._fight._ch2_node_id
        if _nid is not None:
            _per = (info or {}).get("per_node_expected_wave_kills") or {}
            _pn = _per.get(str(_nid))
            if isinstance(_pn, int) and _pn > 0:
                return _pn
        n = (info or {}).get("expected_wave_kills")
        return n if isinstance(n, int) and n > 0 else 1

    # Tells the game the lock status of the way between two rooms.
    def _push_update_lock_info(self, room_num: int, target_room_num: int, lock_status: bool) -> None:
        try:
            self._fight.push("gs2c_update_lock_info", {
                "room_num": room_num,
                "target_room_num": target_room_num,
                "lock_status": lock_status,
                })
            self._fight.log(f"[fs] pushed gs2c_update_lock_info "
                     f"(room_num={room_num} <-> target_room_num={target_room_num}, "
                     f"lock_status={lock_status})")
        except Exception as e:
            self._fight.log(f"[fs] push update_lock_info ({room_num}<->{target_room_num}) failed: {e}")

    # Tells the scene the room's pass status, 1 once the room's fight is done.
    def _push_room_pass_status(self, status: int = 1) -> None:
        try:
            pack_args = seri.pack(status)
            self._fight.push("gs2c_call_scene", {
                "method": "room_pass_status",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene room_pass_status (status={status})")
        except Exception as e:
            self._fight.log(f"[fs] push room_pass_status (status={status}) failed: {e}")

    # Answers the game asking to unlock the way to `target_room_num`, which is always allowed.
    def _on_unlock_next_room(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        target_room_num = body.get("target_room_num") if body else None
        self._fight.log(f"[fs] c2gs_unlock_next_room target_room_num={target_room_num}")
        if session_id is not None:
            self._fight.send_reply("c2gs_unlock_next_room", session_id, {"errcode": 0, "target_room_num": target_room_num}, proto_id)
        return

    # Handles the exit door of an endless mode floor: sends the player to the next floor and reports the floor's progress.
    # A crossing before the floor's fight ended, another door, or a transition already running is ignored.
    # On the last floor the run is ended and its final progress is reported instead.
    def _handle_infinite_floor_tp(self, src_tp_dir: int) -> None:
        info = brute_data.STAGES.get(self._fight.current_point_id)
        if not info:
            return
        floors = info["floors"]
        idx = self._fight._infinite_floor_idx
        if self._is_infinite_crossing_ignored(src_tp_dir, idx):
            return
        now = time.time()
        progress = {
            "fight_time": self._fight._infinite_time_base + int(now - (self._fight._infinite_run_start_time or now)),
            "floor_kills": self._fight.wave_kill_count,
            "floor_seconds": now - (self._fight._infinite_fight_start_time or now),
        }
        gate_session = self._fight._gate_session()
        if idx >= len(floors):
            self._end_infinite_run(gate_session, idx, len(floors), progress)
            return
        self._push_infinite_floor_advance(gate_session, info["tower_id"], idx, src_tp_dir, progress)
        self._arm_tp_transition()
        self._fight._infinite_floor_idx = idx + 1
        self._fight.current_floor_id = floors[idx]
        self._fight.current_room_num = 1
        self._fight._tp_points_created = set()
        self._fight._tp_points_to_reveal = []
        self._fight.fight_end_seen = False
        self._fight.wave_kill_count = 0
        self._fight._infinite_fight_start_time = time.time()

    # Whether a crossing on endless floor `idx` is to be ignored, which is logged with its reason.
    # The reasons are another door than the end door, the floor's fight not ended yet, or a transition already running.
    def _is_infinite_crossing_ignored(self, src_tp_dir: int, idx: int) -> bool:
        if src_tp_dir != self._INFINITE_END_DIR:
            self._fight.log(f"[fs] INFINITE judge_tp src_tp_dir={src_tp_dir} != EndDir"
                     f"({self._INFINITE_END_DIR}) on floor {idx} -- ignoring")
            return True
        if not self._fight.fight_end_seen:
            self._fight.log(f"[fs] INFINITE judge_tp on floor {idx} before its "
                     f"fight_end -- premature/standing area trigger, ignoring")
            return True
        if self._fight._tp_transition_in_flight:
            self._fight.log("[fs] INFINITE judge_tp -- transition already in flight, ignoring dup")
            return True
        return False

    # Ends the endless run on its last floor `idx` of `floor_count` by reporting its final progress.
    # A run that the fight end already settled is only logged. `progress` are the arguments of the progress report.
    def _end_infinite_run(self, gate_session, idx, floor_count, progress) -> None:
        if self._fight._infinite_run_settled:
            self._fight.log(f"[fs] INFINITE judge_tp on FINAL floor {idx}/{floor_count} "
                     f"-- already settled by fight_end, ignoring")
            return
        self._fight.log(f"[fs] INFINITE judge_tp on FINAL floor {idx}/{floor_count} "
                 f"-- end of run (fallback), pushing final progress "
                 f"(elapsed={progress['fight_time']}s, kills={progress['floor_kills']})")
        if gate_session is not None:
            try:
                gate_session.brute_force.floor_progress(
                    floor_idx=idx, **progress, run_end=True)
                self._fight._infinite_run_settled = True
            except Exception as e:
                self._fight.log(f"[fs] INFINITE final push_infinite_progress failed: {e}")

    # Tells the gate the player left endless floor `idx` and reports the floor's progress.
    # A missing gate session drops the push, logged. `tower_id` is the endless tower and `progress` the report's arguments.
    def _push_infinite_floor_advance(self, gate_session, tower_id, idx: int, src_tp_dir: int, progress: dict) -> None:
        payload = floors.tp_room_body(tower_id, idx, 1, src_tp_dir)
        if gate_session is not None:
            gate_session.fight_link.push_tp_room(payload)
            self._fight.log(f"[fs] INFINITE floor advance {idx}->{idx + 1} -- pushed gs2c_tp_room "
                     f"(floor_idx={idx}, room_num=1, src_tp_dir={src_tp_dir})")
            try:
                gate_session.brute_force.floor_progress(
                    floor_idx=idx, **progress)
            except Exception as e:
                self._fight.log(f"[fs] INFINITE push_infinite_progress failed: {e}")
        else:
            self._fight.log("[fs] WARNING: INFINITE floor advance -- no live gate session, "
                     "gs2c_tp_room DROPPED")
