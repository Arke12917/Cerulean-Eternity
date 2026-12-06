# The scene calls that save what happened in a room, so a resume or a later visit finds it again.

from typing import Optional
from features.story_mazes import data as maze_tables
from features.room_scripts import index as room_index
from features.room_scripts import walk as room_walk
import state_store
from core import seri

from features.fight_connection.fight_reports import SceneReports
from features.room_scripts.fight_story_events import StoryEvents
from core.scene_router import SceneCall


# The scene saves of one fight connection.
class SceneSaves(SceneReports, StoryEvents):
    # `fight` is the fight session whose scene saves these are.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to
        self._last_settle_push_signal = None    # the story end that released the last node exit, so a duplicate of it can retry the push; none at the start
        self._last_settle_push_retried = False    # whether that retry was used, since it may run once

    # Scene call save_scene_data: records a moved platform or a hidden scene effect of the room, to be replayed on a resume.
    def _scene_save_scene_data(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "save_scene_data":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                _sub = decoded_args[0] if len(decoded_args) > 0 else None
                _data = decoded_args[1] if len(decoded_args) > 1 else None
                if (_sub == "plat" and isinstance(_data, dict)
                        and _data.get("name") and self._fight.current_floor_id is not None
                        and self._fight.current_room_num is not None):
                    self._fight.run_audit._audit("plat", {"name": _data["name"],
                                         "anim": _data.get("anim"),
                                         "is_move": bool(_data.get("is_move"))})
                    self._fight.log(f"[fs] save_scene_data plat name={_data['name']!r} "
                             f"anim={_data.get('anim')!r} is_move={_data.get('is_move')} "
                             f"for room_num={self._fight.current_room_num} -- persisted")
                elif (_sub == "effect_status_obj" and isinstance(_data, dict)
                      and _data.get("effect_name") and self._fight.current_floor_id is not None
                      and self._fight.current_room_num is not None):
                    self._fight.run_audit._audit("effect_status", {"effect_name": _data["effect_name"]})
                    self._fight.log(f"[fs] save_scene_data effect_status_obj "
                             f"effect_name={_data['effect_name']!r} for "
                             f"room_num={self._fight.current_room_num} -- persisted")
                else:
                    self._fight.log(f"[fs] save_scene_data unhandled sub_action: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] save_scene_data pack_args decode failed: {e}")

    # Scene call auto_save_scene_data: records an area of the room that was removed, so it is not triggered again.
    def _scene_auto_save_scene_data(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "auto_save_scene_data":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                sub_action = decoded_args[0] if len(decoded_args) > 0 else None
                data = decoded_args[1] if len(decoded_args) > 1 else None
                if sub_action == "remove_area" and isinstance(data, dict):
                    key = data.get("key")
                    tag = data.get("tag")
                    if (isinstance(key, str) and key and self._fight.current_floor_id is not None
                            and self._fight.current_room_num is not None and self._fight.account_id):
                        state_store.mark_area_removed(
                            self._fight.account_id, self._fight.current_floor_id, self._fight.current_room_num,
                            key, tag)
                        self._fight.run_audit._audit("area_removed", {"key": key, "tag": tag})
                        _rrk = (self._fight.current_floor_id, self._fight.current_room_num)
                        _rlst = self._fight._replay_removed_areas.setdefault(_rrk, [])
                        _rent = {"key": key, "tag": tag}
                        if _rent not in _rlst:
                            _rlst.append(_rent)
                        self._fight.log(f"[fs] auto_save_scene_data remove_area key={key!r} "
                                 f"tag={tag!r} for room_num={self._fight.current_room_num} -- persisted")
                    else:
                        self._fight.log(f"[fs] auto_save_scene_data remove_area has no usable "
                                 f"key/room context: {decoded_args}")
                else:
                    self._fight.log(f"[fs] auto_save_scene_data unhandled sub_action: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] auto_save_scene_data pack_args decode failed: {e}")

    # Scene call save_sceneobj_visible: records whether a scene object of the room is shown, unless the scene manages it itself.
    # A maze replay room keeps nothing, and a wall the entry events manage is left to the client.
    def _scene_save_sceneobj_visible(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "save_sceneobj_visible":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                _path = decoded_args[0] if len(decoded_args) > 0 else None
                _vis = decoded_args[1] if len(decoded_args) > 1 else None
                _sob_rk = (self._fight.current_floor_id, self._fight.current_room_num)
                if (isinstance(_path, str) and _path and _vis is not None
                        and _sob_rk in maze_tables.FRESH_ENTRY_ROOMS):
                    self._fight.log(f"[fs] save_sceneobj_visible path={_path!r} "
                             f"visible={bool(_vis)} in maze replay room "
                             f"{_sob_rk} -- not persisting (client owns it)")
                elif (isinstance(_path, str) and _path and _vis is not None
                        and self._fight.scene_sync._sceneobj_onenter_managed(_path)):
                    self._fight.log(f"[fs] save_sceneobj_visible path={_path!r} "
                             f"visible={bool(_vis)} -- ON_ENTER-managed, "
                             f"not persisting (client re-applies it)")
                    if _vis:
                        self._fight.scene_sync._push_clear_onenter_managed_walls()
                elif (isinstance(_path, str) and _path and _vis is not None
                        and self._fight.current_floor_id is not None
                        and self._fight.current_room_num is not None):
                    _vis = bool(_vis)
                    _rk = (self._fight.current_floor_id, self._fight.current_room_num)
                    self._fight._scene_obj_visible.setdefault(_rk, {})[_path] = {
                        "visible": _vis}
                    if self._fight.account_id:
                        state_store.persist_scene_obj(
                            self._fight.account_id, self._fight.current_floor_id,
                            self._fight.current_room_num, _path, _vis)
                        self._fight.run_audit._audit("scene_obj", {"path": _path, "visible": _vis})
                    self._fight.log(f"[fs] save_sceneobj_visible path={_path!r} "
                             f"visible={_vis} for room_num={self._fight.current_room_num} "
                             f"-- persisted")
                else:
                    self._fight.log(f"[fs] save_sceneobj_visible unusable pack_args: "
                             f"{decoded_args}")
            except Exception as e:
                _raw = body.get("pack_args", b"")
                if isinstance(_raw, str):
                    _raw = _raw.encode("latin-1", "replace")
                self._fight.log(f"[fs] save_sceneobj_visible pack_args decode failed: {e}\n"
                         f"      RAW HEX ({len(_raw)}B): {_raw.hex()}")

    # Scene call actvie_obstacle: records an obstacle of the room that was switched on or off.
    def _scene_actvie_obstacle(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "actvie_obstacle":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                _k = decoded_args[0] if len(decoded_args) > 0 else None
                _tag = decoded_args[1] if len(decoded_args) > 1 else None
                _act = bool(decoded_args[2]) if len(decoded_args) > 2 else False
                _kk = _k if (isinstance(_k, str) and _k) else (
                    _tag if isinstance(_tag, str) and _tag else None)
                if _kk and self._fight.current_floor_id is not None and self._fight.current_room_num is not None:
                    self._fight.run_audit._audit("obstacle", {"key": _k, "tag": _tag, "active": _act})
                    self._fight.log(f"[fs] actvie_obstacle key={_k!r} tag={_tag!r} "
                             f"active={_act} for room_num={self._fight.current_room_num} -- persisted")
                else:
                    self._fight.log(f"[fs] actvie_obstacle no usable key/room: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] actvie_obstacle pack_args decode failed: {e}")

    # Scene call set_route_status: saves that the way between two rooms of the floor opened or closed, and tells the game.
    def _scene_set_route_status(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "set_route_status":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                _rn = int(decoded_args[0]) if len(decoded_args) > 0 else None
                _tgt = int(decoded_args[1]) if len(decoded_args) > 1 else None
                _is_open = bool(decoded_args[2]) if len(decoded_args) > 2 else None
                if (_rn is not None and _tgt is not None and _is_open is not None
                        and self._fight.account_id and self._fight.current_floor_id is not None):
                    state_store.set_route_status(
                        self._fight.account_id, self._fight.current_floor_id, _rn, _tgt, _is_open)
                    self._fight.run_audit._audit("route_status", {
                        "a": _rn, "b": _tgt, "open": _is_open})
                    gate_session = self._fight._gate_session()
                    if gate_session is not None:
                        gate_session.fight_link.push_lock(_rn, _tgt, _is_open)
                        self._fight.log(f"[fs] set_route_status({decoded_args}) floor="
                                 f"{self._fight.current_floor_id} -- persisted + pushed "
                                 f"gs2c_update_lock_info ({'open' if _is_open else 'closed'})")
                    else:
                        self._fight.log(f"[fs] set_route_status({decoded_args}) floor="
                                 f"{self._fight.current_floor_id} -- persisted; NO live gate "
                                 f"session, live lock push DROPPED (takes effect next relog)")
                else:
                    self._fight.log(f"[fs] set_route_status decoded pack_args unusable: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] set_route_status pack_args decode failed: {e}")

    # Scene call set_sync_save_var: stores a scene variable for the room or the whole tower, and saves it unless it re-arms.
    # The training room's reset and fill markers act on the training room instead, and a node's recovery variable is held.
    def _scene_set_sync_save_var(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "set_sync_save_var":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                key = decoded_args[0] if len(decoded_args) > 0 else None
                value = decoded_args[1] if len(decoded_args) > 1 else None
                is_save = decoded_args[2] if len(decoded_args) > 2 else None
                train_marker = self._act_on_training_marker(key)
                recovery_held = self._hold_recovery_var(key, value)
                if recovery_held or train_marker:
                    return
                if isinstance(key, str) and key:
                    self._store_sync_var(key, value, is_save, decoded_args)
                else:
                    self._fight.log(f"[fs] set_sync_save_var decoded pack_args has no usable "
                             f"key: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] set_sync_save_var pack_args decode failed: {e}")

    # Acts on the variable `key` when it is one of the training room's markers, and says whether it was.
    # The reset marker resets the damage meter, and the two fill markers fill the combo or ultimate meter.
    def _act_on_training_marker(self, key) -> bool:
        train_marker = (key == self._fight._TRAIN_RESET_VAR and self._fight.training._is_training_fight())
        if train_marker:
            self._fight.training._train_reset()
            self._fight.log("[fs] training room: dummy respawned -> damage meter reset")
        elif key in (self._fight._TRAIN_FILL_COMBO_VAR, self._fight._TRAIN_FILL_ULT_VAR) and self._fight.training._is_training_fight():
            train_marker = True
            try:
                self._fight.training._train_fill(key)
            except Exception as e:
                self._fight.log(f"[fs] training room fill failed: {e}")
        return train_marker

    # Forces a node's recovery variable back to its value when the client sets it again to another, and says whether it did.
    def _hold_recovery_var(self, key, value: Optional[str]) -> bool:
        if isinstance(key, str) and key:
            recovery_vars = self._fight.node_exits._node_continue_recovery_vars()
            if recovery_vars and key in recovery_vars and value != recovery_vars[key]:
                room_key = (self._fight.current_floor_id, self._fight.current_room_num)
                self._fight.room_sync_vars.setdefault(room_key, {})[key] = recovery_vars[key]
                self._fight.log(f"[fs] node-continue recovery: client re-set "
                         f"{key}={value!r}; forcing {key}={recovery_vars[key]!r}")
                self._fight.scene_state._push_set_sync_var(key, recovery_vars[key])
                return True
        return False

    # Stores the variable `key` for the whole tower when `is_save` is set, else for the room, and saves it.
    # An escort segment's gate variable is not saved, so it re-arms when the run resumes. `decoded_args` is for the log.
    # A variable that already holds this value is left alone: some room scripts set a variable again on every frame
    # (stage 1-8's `break3`), and logging, saving and auditing each of those would hold up the answers that follow.
    def _store_sync_var(self, key: str, value, is_save, decoded_args: tuple) -> None:
        held = self._fight.tower_sync_vars if is_save else self._fight.room_sync_vars.get(
            (self._fight.current_floor_id, self._fight.current_room_num), {})
        if key in held and type(held[key]) is type(value) and held[key] == value:
            return
        if is_save:
            self._fight.tower_sync_vars[key] = value
            self._fight.log(f"[fs] set_sync_save_var({decoded_args}) -- stored "
                     f"TOWER-WIDE (ValidInTower=true): {key}={value!r}")
        else:
            room_vars = self._fight.room_sync_vars.setdefault(
                (self._fight.current_floor_id, self._fight.current_room_num), {})
            room_vars[key] = value
            self._fight.log(f"[fs] set_sync_save_var({decoded_args}) -- stored "
                     f"room-scoped for room_num={self._fight.current_room_num}: "
                     f"{key}={value!r}")
        segment_gate = key in maze_tables.ESCORT_FLAGS.get(
            (self._fight.current_floor_id, self._fight.current_room_num), ())
        if segment_gate:
            self._fight.log(f"[fs] set_sync_save_var({key!r}) -- escort-segment "
                     f"gate var, NOT persisted (re-arms on resume)")
        elif self._fight.account_id and self._fight.current_floor_id is not None:
            state_store.persist_scene_var(
                self._fight.account_id, self._fight.current_floor_id,
                self._fight.current_room_num, key, value,
                "tower" if is_save else "custom")
            self._fight.run_audit._audit("scene_var", {
                "name": key, "value": value,
                "kind": "tower" if is_save else "custom"})

    # Scene calls set_custom_variable and set_forever_variable: stores a variable that is set, for the room or the tower.
    # A variable of a replay room is not kept, and a temporary one is not saved.
    # `call` is the scene call, with its method name and its packed arguments in the request body.
    def _scene_set_custom_variable_etc(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method in ("set_custom_variable", "set_forever_variable"):
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                variable_name = decoded_args[0] if decoded_args else None
                _rk = (self._fight.current_floor_id, self._fight.current_room_num)
                if not (isinstance(variable_name, str) and variable_name):
                    self._fight.log(f"[fs] {method} decoded pack_args has no usable "
                             f"variable name: {decoded_args}")
                elif _rk in maze_tables.FRESH_ENTRY_ROOMS:
                    self._fight.log(f"[fs] {method}({variable_name!r}) for "
                             f"replay room {_rk} -- NOT stored (re-arms "
                             f"each entry)")
                elif method == "set_forever_variable":
                    self._fight._forever_vars.setdefault(_rk, set()).add(variable_name)
                    if self._fight.account_id and self._fight.current_floor_id is not None:
                        state_store.persist_scene_var(
                            self._fight.account_id, self._fight.current_floor_id,
                            self._fight.current_room_num, variable_name, True, "forever")
                        self._fight.run_audit._audit("scene_var", {
                            "name": variable_name, "value": True,
                            "kind": "forever"})
                    self._fight.log(f"[fs] set_forever_variable({variable_name!r}) for "
                             f"room_num={self._fight.current_room_num} -- persisted forever")
                else:
                    _btemp = bool(decoded_args[1]) if len(decoded_args) > 1 else False
                    _btower = bool(decoded_args[2]) if len(decoded_args) > 2 else False
                    if _btower:
                        self._fight.tower_sync_vars[variable_name] = True
                    else:
                        self._fight.room_sync_vars.setdefault(_rk, {})[variable_name] = True
                    if (not _btemp and self._fight.account_id
                            and self._fight.current_floor_id is not None):
                        state_store.persist_scene_var(
                            self._fight.account_id, self._fight.current_floor_id,
                            self._fight.current_room_num, variable_name, True,
                            "tower" if _btower else "custom")
                        self._fight.run_audit._audit("scene_var", {
                            "name": variable_name, "value": True,
                            "kind": "tower" if _btower else "custom"})
                    self._fight.log(f"[fs] set_custom_variable({variable_name!r}, "
                             f"temp={_btemp}, tower={_btower}) for "
                             f"room_num={self._fight.current_room_num}"
                             + ("" if _btemp else " -- persisted"))
            except Exception as e:
                self._fight.log(f"[fs] {method} pack_args decode failed: {e}")

    # Scene call on_reversible_timeline_end: records which reversible timeline of the room finished, by its configured path.
    def _scene_on_reversible_timeline_end(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "on_reversible_timeline_end":
            try:
                _rt_args = seri.unpack(body.get("pack_args", ""))
                _rt_path = _rt_args[0] if _rt_args and len(_rt_args) > 0 else None
                if (isinstance(_rt_path, str) and _rt_path
                        and self._fight.current_floor_id is not None
                        and self._fight.current_room_num is not None):
                    _slid = self._fight.scene_state._current_scene_logic_id()
                    _cfg_map = room_index.REVERSIBLE_TIMELINES.get(_slid) or {}
                    _cfg = _cfg_map.get(room_walk.timeline_key(_rt_path))
                    if _cfg:
                        _pay = {"path": _cfg["path"], "plat": _cfg["plat"],
                                "rewind": _cfg["rewind"]}
                        _matched = f"matched raw config Path {_cfg['path']!r}"
                    else:
                        _pay = {"path": _rt_path}
                        _matched = "NO raw-config match -- storing echoed path as-is"
                    self._fight.run_audit._audit("reversible_timeline", _pay)
                    self._fight.log(f"[fs] on_reversible_timeline_end path={_rt_path!r} "
                             f"for room_num={self._fight.current_room_num} -- {_matched}")
                else:
                    self._fight.log(f"[fs] on_reversible_timeline_end unusable pack_args: "
                             f"{_rt_args}")
            except Exception as e:
                self._fight.log(f"[fs] on_reversible_timeline_end decode failed: {e}")
