# The exit doors a fight creates in a room and the glow that shows them open.

from features.story_mazes import data as maze_tables
from features.fight_rooms import data as fight_rooms
from features.room_scripts import data as script_settings
from features.room_scripts import index as room_index
import state_store
from core import seri
from features.brute_force import data as brute_data


# The exit door behaviour of a fight.
class TpPoints:
    # Creates exit door `tp_dir` (the object named `pos_key`) in the scene, once, and queues its glow for the next heartbeat.
    # A side story node that ends on its own offers no exit, unless the call is `scripted`.
    def _push_create_tp_point(self, pos_key: str, tp_dir: int, scripted: bool = False) -> None:
        if pos_key in self._fight._tp_points_created:
            return
        _blk = None if scripted else getattr(self._fight.stage_machine._ss_machine(), "blocks_exit", None)
        if _blk is not None and _blk(tp_dir):
            self._fight.log(f"[fs] tp point {pos_key} not created: the exit out of a node that ends on its own (no TpDir) is not offered")
            return
        try:
            pack_args = seri.pack("Fx_Transmit3", pos_key, pos_key, 0, None, None)
            self._fight.push("gs2c_call_scene", {
                "method": "create_world_model_on_position",
                "pack_args": pack_args,
                })
            self._fight._tp_points_created.add(pos_key)
            self._fight.log(f"[fs] pushed gs2c_call_scene create_world_model_on_position "
                     f"(object_name=Fx_Transmit3, pos_key={pos_key})")

            self._fight._tp_points_to_reveal.append(tp_dir)
            self._fight.log(f"[fs] queued show_tp_point_effect (tp_dir={tp_dir}) for next heartbeat")
        except Exception as e:
            self._fight.log(f"[fs] push create_world_model_on_position ({pos_key}) failed: {e}")

    # Makes the exit door `tp_dir` glow, which tells the player it is open.
    def _push_show_tp_point_effect(self, tp_dir: int) -> None:
        try:
            pack_args = seri.pack(tp_dir)
            self._fight.push("gs2c_call_scene", {
                "method": "show_tp_point_effect",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene show_tp_point_effect (tp_dir={tp_dir})")
        except Exception as e:
            self._fight.log(f"[fs] push show_tp_point_effect (tp_dir={tp_dir}) failed: {e}")

    # Hides the glow of exit door `tp_dir`, for a door the player may not use.
    def _push_hide_tp_point_effect(self, tp_dir: int) -> None:
        try:
            pack_args = seri.pack(tp_dir)
            self._fight.push("gs2c_call_scene", {
                "method": "hide_tp_point_effect",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene hide_tp_point_effect (tp_dir={tp_dir})")
        except Exception as e:
            self._fight.log(f"[fs] push hide_tp_point_effect (tp_dir={tp_dir}) failed: {e}")

    # Creates the exit doors the current room offers once its fight is done, and hides the glow of those it does not.
    # Maze rooms use their own doors and wait for their own fight. A door that a scripted event has not opened stays hidden.
    # Chapter 3 never offers the way back to before the node's first room.
    def _push_create_room_tp_points(self) -> None:
        if self._fight.current_floor_id is None or self._fight.current_room_num is None:
            return
        if self._push_conceptual_maze_exit() or self._push_native_maze_exit():
            return
        maze_key = (self._fight.current_floor_id, self._maze_ref_room_num())
        maze_waypoints = maze_tables.DOORS.get(maze_key)
        if maze_waypoints:
            for src_dir in maze_waypoints:
                self._push_create_tp_point(f"tp{src_dir}", src_dir)
            return
        if not self._fight.fight_end_seen and not script_settings.FORCE_ALL_EXITS_OPEN:
            self._fight.log(f"[fs] _push_create_room_tp_points: room (floor="
                     f"{self._fight.current_floor_id}, room_num={self._fight.current_room_num}) "
                     f"hasn't reported its own real fight_end yet -- deferring TP "
                     f"creation/reveal to the fight_end handler's own call")
            return
        if self._fight.current_point_id in brute_data.STAGES:
            self._push_create_tp_point(f"tp{self._INFINITE_END_DIR}",
                                       self._INFINITE_END_DIR)
            return
        room_data = fight_rooms.MAP_CONNECT.get(self._fight.current_floor_id, {}).get(self._fight.current_room_num)
        if not room_data:
            return
        self._push_room_connection_points(room_data)
        if (self._fight.current_floor_id, self._fight.current_room_num) in maze_tables.PICK_ROOM_OF_PUNISHMENT:
            real_dirs = {int(d) for d in room_data.get("connections", {})}
            for src_dir in (1, 2, 3, 4):
                if src_dir not in real_dirs:
                    self._push_hide_tp_point_effect(src_dir)

    # Creates the one exit door `exit_dir` and hides the glow of the other three, for a room with a single way out.
    def _push_only_exit_point(self, exit_dir: int) -> None:
        self._push_create_tp_point(f"tp{exit_dir}", exit_dir)
        for d in (1, 2, 3, 4):
            if d != exit_dir:
                self._push_hide_tp_point_effect(d)

    # Handles a maze room loaded into the slot that has a follow-up: its exit waits for the fight, then is the one door.
    # Answers whether the room was handled, so that the caller stops.
    def _push_conceptual_maze_exit(self) -> bool:
        maze_room = self._fight._maze_conceptual_room
        if (maze_room is not None
                and (self._fight.current_floor_id, maze_room) not in maze_tables.CORRECT_DOORS):
            done = (maze_tables.SCENES.get((self._fight.current_floor_id, maze_room)) or {}).get("on_done")
            if isinstance(done, tuple):
                if not self._fight.fight_end_seen:
                    self._fight.log(f"[fs] _push_create_room_tp_points: maze conceptual "
                             f"room {maze_room} (floor={self._fight.current_floor_id}) fight not "
                             f"done yet -- deferring exit-tp creation to fight_end")
                    return True
                exit_dir = done[2] if done[0] == "room" else (
                    maze_tables.SCENES[(self._fight.current_floor_id, maze_room)]["loop"] or [1])[0]
                self._push_only_exit_point(exit_dir)
                return True
        return False

    # Handles a native maze room: its exit waits for the fight, then is the one door. Answers whether the room was handled.
    def _push_native_maze_exit(self) -> bool:
        native = maze_tables.NATIVE_EXITS.get((self._fight.current_floor_id, self._fight.current_room_num))
        if native is None:
            return False
        if not self._fight.fight_end_seen:
            self._fight.log(f"[fs] _push_create_room_tp_points: native maze room "
                     f"({self._fight.current_floor_id}, {self._fight.current_room_num}) fight "
                     f"not done -- deferring exit-tp to fight_end")
            return True
        self._push_only_exit_point(native[2])
        return True

    # Creates the door of each connection of an ordinary room, and hides the glow of those the player may not use.
    # A door is withheld when the scene gates it on a fight end event that was never earned.
    # A chapter 3 door that leads back to before the node's first room is hidden. `room_data` is the room's row of the map.
    def _push_room_connection_points(self, room_data: dict) -> None:
        no_backward = self._fight._ch3_no_backward_tp
        skip_back = (no_backward is not None
                     and no_backward[0]
                     == (self._fight.current_floor_id, self._fight.current_room_num))
        back_limit = no_backward[1] if skip_back else None
        room_key = (self._fight.current_floor_id, self._fight.current_room_num)
        gated_dirs = room_index.FIGHT_END_DOORS.get(self._fight.scene_state._current_scene_logic_id() or "")
        route_status = (state_store.get_route_status(self._fight.account_id)
                        if (gated_dirs and self._fight.account_id) else {})
        for src_dir, conn in room_data.get("connections", {}).items():
            if gated_dirs and src_dir in gated_dirs:
                earned = self._is_exit_earned(src_dir, conn, room_key, route_status)
                if not earned and not script_settings.FORCE_ALL_EXITS_OPEN:
                    self._fight.log(f"[fs] _push_create_room_tp_points: withholding "
                             f"FIGHT_END-gated exit dir {src_dir} for room "
                             f"{self._fight.current_room_num} (floor="
                             f"{self._fight.current_floor_id}) -- this room's own "
                             f"scripted FIGHT_END->OPEN_APPOINT_TP_DIR event "
                             f"has never actually fired/been earned for this "
                             f"account, even though fight_end_seen is true")
                    self._push_hide_tp_point_effect(src_dir)
                    continue
            if skip_back and back_limit is not None and self._is_backward_exit_point(src_dir, conn, back_limit):
                self._push_hide_tp_point_effect(src_dir)
                continue
            self._push_create_tp_point(f"tp{src_dir}", src_dir)

    # Whether the exit `src_dir` of the room `room_key` was earned: opened by the scripted event, or its route marked open.
    # `conn` is the connection row and `route_status` the account's route marks by "floor:low-high" key.
    def _is_exit_earned(self, src_dir: int, conn: dict, room_key: tuple, route_status: dict) -> bool:
        target_room = (conn or {}).get("target_room_num")
        earned = bool(self._fight._appoint_tp_dirs_opened.get(room_key, {}).get(src_dir))
        if not earned and target_room is not None:
            low, high = sorted((int(self._fight.current_room_num), int(target_room)))
            earned = route_status.get(f"{self._fight.current_floor_id}:{low}-{high}") is True
        return earned

    # Whether the exit `src_dir` leads back to a room before the node's first one (`back_limit`); logs it when so.
    # `conn` is the connection row.
    def _is_backward_exit_point(self, src_dir: int, conn: dict, back_limit: int) -> bool:
        target_room = (conn or {}).get("target_room_num")
        target_logic = ((fight_rooms.MAP_CONNECT.get(self._fight.current_floor_id, {})
                         .get(target_room) or {}).get("logic_num"))
        if target_logic is not None and target_logic < back_limit:
            self._fight.log(f"[fs] _push_create_room_tp_points: skipping BACKWARD "
                     f"exit dir {src_dir} (-> room {target_room}/logic {target_logic} "
                     f"< node-first {back_limit}) for {self._fight.current_room_num}")
            return True
        return False

    # Creates the navigator effect `name` in the scene, open or closed (`is_open`), and as a continued run's when `is_continue`.
    def _push_navigator_effect(self, name: str, is_open: bool = True, is_continue: bool = False) -> None:
        try:
            pack_args = seri.pack(name, is_open, is_continue)
            self._fight.push("gs2c_call_scene", {
                "method": "create_navigator_effect",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene create_navigator_effect "
                     f"(name={name!r}, is_open={is_open}, is_continue={is_continue})")
        except Exception as e:
            self._fight.log(f"[fs] push create_navigator_effect ({name}) failed: {e}")
