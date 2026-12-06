# The scene calls that open the doors of a room: the exit gates, a shared-boundary retry and a door in a chosen direction.

from features.story_data import chapter2 as story_ch2
from features.fight_rooms import data as fight_rooms
from features.room_scripts import index as room_index, kinds as room_kinds
import state_store
from core import seri

from features.battle_team.fight_squad_calls import SquadCalls
from features.fight_rooms.fight_stage_calls import StageCalls
from features.fight_rooms.fight_node_continue import NodeContinue
from core.scene_router import SceneCall


# The door scene calls of one fight connection.
class SceneActions(SquadCalls, StageCalls, NodeContinue):
    # `fight` is the fight session whose door scene calls these are.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to
        self._node_continue_last_room = None    # the room of the last chapter_node_continue call, so a repeat in the same room is not taken as progress; none at the start

    # Scene call open_all_transmit, first handler: marks the exit gate variables of the room as met.
    # The call is the real signal, since the room's script never reports those variables by name.
    def _scene_open_all_transmit(self, call: SceneCall) -> None:
        method = call.method
        if method == "open_all_transmit":
            _rk_oat = (self._fight.current_floor_id, self._fight.current_room_num)
            if self._fight.current_floor_id is not None and self._fight.current_room_num is not None:
                _oat_vars = self._fight.transitions._room_tp_gate_unmet(
                    self._fight.current_floor_id, self._fight.current_room_num)
                if _oat_vars:
                    _bucket_oat = self._fight.room_sync_vars.setdefault(_rk_oat, {})
                    for _v_oat in _oat_vars:
                        _bucket_oat[_v_oat] = True
                        self._fight.run_audit._audit("scene_var",
                                    {"name": _v_oat, "value": True, "kind": "custom"})
                    self._fight.log(f"[fs] open_all_transmit received for room_num="
                             f"{self._fight.current_room_num} -- marking its own "
                             f"exit-TP gate var(s) {_oat_vars} satisfied (this "
                             f"room's script never separately reports them by "
                             f"name, this report IS the real signal)")

    # Scene call open_all_transmit, second handler: on a retried shared-boundary settle, treats the call as the room finishing.
    # The room is marked passed and its exit doors are created so the player can go on.
    def _scene_open_all_transmit_2(self, call: SceneCall) -> None:
        method = call.method
        if method == "open_all_transmit" and self._fight.node_exits._is_shared_boundary_settle_retry():
            if (not self._fight.fight_end_seen and self._fight.current_floor_id is not None
                    and self._fight.current_room_num is not None):
                self._fight.fight_end_seen = True
                self._fight._cleared_rooms.add(
                    (self._fight.current_floor_id, self._fight.current_room_num))
                self._fight.transitions._push_room_pass_status(1)
                self._fight.transitions._push_create_room_tp_points()
                self._fight.log(f"[fs] shared-boundary settle retry: escort "
                         f"OPEN_ALL_TRANSMIT for room_num={self._fight.current_room_num} "
                         f"-- treated as room-finish; opened room_tp_open + "
                         f"created exit TPs so the player can proceed")

    # Scene call open_appoint_tp_dir: opens the door in direction `dir` early, and saves the route when the room's end gates it.
    # Rooms that must still play their own finish keep it, so the door appears without the room passing.
    def _scene_open_appoint_tp_dir(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "open_appoint_tp_dir":
            n_dir, s_name = self._read_appoint_args(body)
            if n_dir is None:
                self._fight.log("[fs] open_appoint_tp_dir: no usable direction -- ignored")
            else:
                pos_key = s_name or f"tp{n_dir}"
                try:
                    self._create_early_door(n_dir, pos_key)
                    if (self._fight.current_floor_id is not None
                            and self._fight.current_room_num is not None):
                        self._note_early_door(n_dir, pos_key)
                    self._fight.log(f"[fs] open_appoint_tp_dir(dir={n_dir}, name={s_name!r}) "
                             f"-- flipped room_tp_open + created/revealed TP {pos_key!r} "
                             f"early (this room's real finish condition -- STORY_BEGIN -- "
                             f"was already satisfied)")
                except Exception as e:
                    self._fight.log(f"[fs] open_appoint_tp_dir push failed: {e}")

    # The direction and the name of the point in the arguments of the call, or none for each that is missing.
    # Arguments that cannot be read are logged and give none for both.
    def _read_appoint_args(self, body: dict) -> tuple:
        try:
            decoded = seri.unpack(body.get("pack_args", ""))
            n_dir = int(decoded[0]) if len(decoded) > 0 and decoded[0] is not None else None
            s_name = decoded[1] if len(decoded) > 1 and decoded[1] else None
        except Exception as e:
            self._fight.log(f"[fs] open_appoint_tp_dir pack_args decode failed: {e}")
            n_dir, s_name = None, None
        return n_dir, s_name

    # Creates the door point `pos_key` in direction `n_dir`, and passes the room unless it has more of its own to play.
    # A room that must not finish early, or whose script still has an end to run, is only given the door.
    def _create_early_door(self, n_dir: int, pos_key: str) -> None:
        room_id = story_ch2.STORY.map_connect.get(
            self._fight.current_floor_id, {}).get(
            self._fight.current_room_num, {}).get("logic_num")
        if room_id in story_ch2.PREMATURE_FINISH_ROOMS:
            self._fight.log(f"[fs] open_appoint_tp_dir: room_id={room_id} "
                     f"is a _CH2_PREMATURE_FINISH_HAZARD_ROOMS member -- "
                     f"creating the TP without flipping fight_end_seen/"
                     f"room_pass_status (would suppress this room's own "
                     f"remaining wave)")
        elif getattr(self._fight.stage_machine._ss_machine(), "room_ends_from_script", lambda: False)():
            self._fight.log("[fs] open_appoint_tp_dir: this room's script still has a FINISH_END to run -- creating the TP without room_pass_status (a passed room drops the client's fight_end)")
        elif not self._fight.fight_end_seen:
            self._fight.fight_end_seen = True
            self._fight.transitions._push_room_pass_status(1)
        self._fight.transitions._push_create_tp_point(pos_key, n_dir, scripted=True)

    # Notes the door opened early in the room: remembers and audits it, saves its route and fires the modules after the wave.
    def _note_early_door(self, n_dir: int, pos_key: str) -> None:
        room_key = (self._fight.current_floor_id, self._fight.current_room_num)
        self._fight._appoint_tp_dirs_opened.setdefault(room_key, {})[n_dir] = pos_key
        self._fight.run_audit._audit("appoint_tp",
                    {"dir": n_dir, "pos_key": pos_key})
        if (self._fight.account_id
                and n_dir in (room_index.FIGHT_END_DOORS.get(
                    self._fight.scene_state._current_scene_logic_id()) or ())):
            self._save_fight_end_route(n_dir)
        scene_id = self._fight.scene_state._current_scene_logic_id()
        for module_name in (room_index.POST_WAVE_MODULES.get(scene_id) or []):
            self._fight.run_audit._audit_event_fired(room_kinds.Event.FUNC_MODULE,
                                    event_name=module_name)

    # Saves for good that the door in direction `n_dir`, which the room's end gates, is open to the room beyond it.
    def _save_fight_end_route(self, n_dir) -> None:
        target_room_num = (fight_rooms.MAP_CONNECT
                           .get(self._fight.current_floor_id, {})
                           .get(self._fight.current_room_num, {})
                           .get("connections", {})
                           .get(n_dir, {})
                           .get("target_room_num"))
        if target_room_num is not None:
            state_store.set_route_status(
                self._fight.account_id, self._fight.current_floor_id,
                self._fight.current_room_num, target_room_num, True)
            self._fight.log(f"[fs] open_appoint_tp_dir: "
                     f"persisted route_status "
                     f"{self._fight.current_floor_id}:"
                     f"{self._fight.current_room_num}<->"
                     f"{target_room_num}=open (FIGHT_END-"
                     f"gated direction, durable)")
