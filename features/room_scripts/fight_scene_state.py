# What a fight knows and tells the scene about the room it is in: variables, ids, door groups and node saves.

from typing import Optional, TYPE_CHECKING
from features.fight_rooms import data as fight_rooms
from features.room_scripts import index as room_index
from core import seri

from features.fight_rooms.fight_finish import RoomFinish
from features.fight_connection.fight_clock import FightClock
from features.fight_rooms.fight_boxes import EpisodeBoxes
from core.router import Router

if TYPE_CHECKING:
    from fighted import Session as FightSession


# The scene state of one fight connection.
class SceneState(RoomFinish, FightClock, EpisodeBoxes):
    # `fight` is the fight session whose scene state this is.
    def __init__(self, fight: "FightSession") -> None:
        self._fight = fight    # the fight session this belongs to
        self._finish_cond_room_key = None    # the room whose finish conditions are loaded, none before the first room
        self._room_finish_conditions = {}    # the finish conditions of that room and whether each is met, none before the first room

    # Tells `router` which messages this feature answers.
    def register(self, router: Router) -> None:
        router.add("c2gs_battle_episode_box", self._on_battle_episode_box)

    # The scene variables of the current room: the tower's, over which the room's own are laid.
    def _current_scene_vars(self) -> dict:
        v = dict(self._fight.tower_sync_vars)
        v.update(self._fight.room_sync_vars.get(
            (self._fight.current_floor_id, self._fight.current_room_num)) or {})
        return v

    # The scene logic id of room `room_num` of floor `floor_id`, or of the current room; None when the room has none.
    def _current_scene_logic_id(self, floor_id: Optional[int] = None, room_num: Optional[int] = None) -> Optional[str]:
        try:
            if floor_id is None:
                floor_id = self._fight.current_floor_id
            if room_num is None:
                room_num = self._fight.current_room_num
            rd = fight_rooms.MAP_CONNECT.get(floor_id, {}).get(room_num)
            ln = rd["logic_num"] if rd else room_num
            info = fight_rooms.ROOM_EVENTS.get(int(ln)) if ln is not None else None
            return info.get("scene_logic_id") if info else None
        except Exception:
            return None

    # Whether talking to NPC `npc_id` would do anything now, judged from the NPC's events and the room's variables.
    # An NPC without events, or an error, counts as consumed, so the talk goes on.
    def _interact_would_do_something(self, npc_id: int) -> bool:
        try:
            room_data = fight_rooms.MAP_CONNECT.get(
                self._fight.current_floor_id, {}).get(self._fight.current_room_num)
            logic_num = (room_data["logic_num"] if room_data
                         else self._fight.current_room_num)
            info = (fight_rooms.ROOM_EVENTS.get(int(logic_num))
                    if logic_num is not None else None)
            slid = info.get("scene_logic_id") if info else None
            events = (room_index.NPC_EVENTS.get(slid, {}).get(int(npc_id))
                      if slid else None)
            if not events:
                return True
            _vars = self._current_scene_vars()

            # Whether one NPC event applies with the room's variables: its condition variable is set, or not set when inverted.
            def _passes(e):
                if not e["cv"]:
                    return True
                val = bool(_vars.get(e["cv"]))
                return (not val) if e["inc"] else val

            passing = [e for e in events if _passes(e)]
            if not passing:
                return False
            if all(e["inc"] and e["cv"] for e in passing):
                return False
            return True
        except Exception as e:
            self._fight.log(f"[fs] _interact_would_do_something({npc_id}) failed: {e} "
                     f"-- defaulting to consume")
            return True

    # Sets the scene variable `key` to `value` in the scene.
    def _push_set_sync_var(self, key: str, value: float) -> None:
        try:
            self._fight.push("gs2c_call_scene", {
                "method": "set_sync_var",
                "pack_args": seri.pack(key, value),
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene set_sync_var ({key}={value!r})")
        except Exception as e:
            self._fight.log(f"[fs] push set_sync_var ({key}={value!r}) failed: {e}")

    # Tells the game that chapter node `node_id` is saved, with its result list, as the highest node reached.
    def _push_chapter_node_save(self, node_id, result_list=None) -> None:
        try:
            self._fight.push("gs2c_chapter_node_save", {
                "node_id": node_id,
                "result_list": result_list or [],
                "max_node_id": node_id,
                })
            self._fight.log(f"[fs] pushed gs2c_chapter_node_save (node_id={node_id}, "
                     f"result_list={result_list or []})")
        except Exception as e:
            self._fight.log(f"[fs] push chapter_node_save failed: {e}")

    # Tells the game to refresh the tower marks; `skip_finish_anim` skips the finish animation.
    def _push_tower_mark_statuses(self, skip_finish_anim: bool) -> None:
        try:
            self._fight.push("gs2c_tower_mark_statuses", {"skip_finish_anim": skip_finish_anim})
            self._fight.log(f"[fs] pushed gs2c_tower_mark_statuses (skip_finish_anim={skip_finish_anim})")
        except Exception as e:
            self._fight.log(f"[fs] push tower_mark_statuses failed: {e}")

    # Sends the game the refreshed info of a room (`room_info`) during a fight.
    def _push_refresh_roominfo_battle(self, room_info) -> None:
        try:
            self._fight.push("gs2c_refresh_roominfo_battle", {"room_info": room_info})
            self._fight.log(f"[fs] pushed gs2c_refresh_roominfo_battle "
                     f"(room_num={room_info.get('room_num')}, "
                     f"room_id={room_info.get('room_id')})")
        except Exception as e:
            self._fight.log(f"[fs] push gs2c_refresh_roominfo_battle failed: {e}")

    # Closes the air wall group `group_id` in the scene.
    def _push_close_air_wave_group(self, group_id: int) -> None:
        try:
            pack_args = seri.pack(int(group_id))
            self._fight.push("gs2c_call_scene", {
                "method": "close_fight_air_wave_group",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene close_fight_air_wave_group "
                     f"(group_id={group_id})")
        except Exception as e:
            self._fight.log(f"[fs] push close_fight_air_wave_group (group_id={group_id}) "
                     f"failed: {e}")

    # Queues the closing of the air wall groups of a room that is already cleared, for the next heartbeat.
    # `reason` says why the room is being entered, for the log.
    def _maybe_queue_air_wave_group_close(self, floor_id: int, room_num: int, reason: str) -> None:
        _rk = (floor_id, room_num)
        if _rk not in self._fight._cleared_rooms:
            return
        _slid = self._current_scene_logic_id(floor_id, room_num)
        _groups = room_index.ENTRY_AIR_WALLS.get(_slid or "")
        if not _groups:
            return
        self._fight._air_wave_groups_to_close.extend(sorted(_groups))
        self._fight.log(f"[fs] room {_rk} already cleared ({reason}) -- queued "
                 f"close_fight_air_wave_group for group(s) {sorted(_groups)} "
                 f"on next heartbeat")
