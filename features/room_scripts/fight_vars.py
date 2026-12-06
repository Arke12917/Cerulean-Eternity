# The saved variables, removed areas, objects and replayed state a fight sends to the scene.

from features.story_mazes import data as maze_tables
from features.chapter_nodes import data as chapter_nodes
from features.room_scripts import data as script_settings
from features.room_scripts import index as room_index
import state_store
from core import seri


# The variable behaviour of the scene sync.
class SceneVars:
    # Whether the scene object `path` is one the scene's entry events manage by themselves in this scene.
    def _sceneobj_onenter_managed(self, path: str) -> bool:
        try:
            slid = self._fight.scene_state._current_scene_logic_id()
            return bool(slid and path in room_index.ENTRY_OBJECTS.get(slid, ()))
        except Exception:
            return False

    # Sends the scene variables of the tower and the room, which the room's scripts read.
    # A room entered afresh gets none, and the room's first-entry mark and its escort flags are left out.
    def _push_sync_tower_var(self) -> None:
        _rk = (self._fight.current_floor_id, self._fight.current_room_num)
        if _rk in maze_tables.FRESH_ENTRY_ROOMS:
            room_vars = {}
        else:
            room_vars = dict(self._fight.room_sync_vars.get(_rk) or {})
            if self._fight.current_point_id is not None:
                room_vars.pop("first_enter", None)
        merged_vars = dict(self._fight.tower_sync_vars)
        merged_vars.update(room_vars)
        for _sgv in maze_tables.ESCORT_FLAGS.get(_rk, ()):
            merged_vars.pop(_sgv, None)
        if not merged_vars:
            return
        try:
            pack_args = seri.pack(merged_vars)
            self._fight.push("gs2c_call_scene", {
                "method": "sync_tower_var",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene sync_tower_var for "
                     f"room_num={self._fight.current_room_num} "
                     f"({len(merged_vars)} var(s): {list(merged_vars.keys())}, "
                     f"{len(self._fight.tower_sync_vars)} tower-wide)")
        except Exception as e:
            self._fight.log(f"[fs] push sync_tower_var failed: {e}")

    # Sends the names of the room's forever variables, which stay set across visits.
    def _push_sync_forever_vars(self) -> None:
        _rk = (self._fight.current_floor_id, self._fight.current_room_num)
        if _rk in maze_tables.FRESH_ENTRY_ROOMS:
            return
        names = sorted(self._fight._forever_vars.get(_rk) or set())
        if not names:
            return
        try:
            pack_args = seri.pack({str(i + 1): n for i, n in enumerate(names)})
            self._fight.push("gs2c_call_scene", {
                "method": "sync_forever_variable_list",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene sync_forever_variable_list for "
                     f"room_num={self._fight.current_room_num} ({len(names)}: {names})")
        except Exception as e:
            self._fight.log(f"[fs] push sync_forever_variable_list failed: {e}")

    # Sends the areas of the room that were removed already, so they are not triggered again.
    # A settle retry in a shared boundary room also removes the settle areas, and a trusted run past node 13 removes "dialog2".
    def _push_sync_remove_area(self) -> None:
        if self._fight.current_floor_id is None or self._fight.current_room_num is None or not self._fight.account_id:
            return
        _rk = (self._fight.current_floor_id, self._fight.current_room_num)
        if self._fight._log_authoritative:
            removed = list(self._fight._replay_removed_areas.get(_rk) or [])
        elif self._fight.run_audit._audit_scope() == "ch3":
            removed = []
        else:
            removed = state_store.get_removed_areas(
                self._fight.account_id, self._fight.current_floor_id, self._fight.current_room_num)
        if self._fight.node_exits._is_shared_boundary_settle_retry():
            _slid_sb = self._fight.scene_state._current_scene_logic_id()
            _have = {r.get("key") for r in removed}
            _extra = [{"key": _ak, "tag": None}
                      for _ak in sorted(room_index.SETTLE_AREAS.get(_slid_sb) or ())
                      if _ak not in _have]
            if _extra:
                removed = list(removed) + _extra
                self._fight.log(f"[fs] shared-boundary settle retry: pre-removing "
                         f"{[e['key'] for e in _extra]} in room_num="
                         f"{self._fight.current_room_num} so the previous node's "
                         f"settle VN can't collide with the node-intro VN")
        _dlg_node13_ci = chapter_nodes.NODE_CHAIN_INDEX.get(13)
        _dlg_trusted = (self._fight._run_start_ci is not None
                        and _dlg_node13_ci is not None
                        and _dlg_node13_ci < self._fight._run_start_ci)
        if (_rk in script_settings.DIALOG_ROOMS and self._fight.account_id
                and _dlg_trusted
                and 13 in state_store.get_finished_node_ids(self._fight.account_id)):
            _have_dlg = {r.get("key") for r in removed}
            if "dialog2" not in _have_dlg:
                removed = list(removed) + [{"key": "dialog2", "tag": None}]
                self._fight.log(f"[fs] behavior_loader: pre-removing 'dialog2' area in "
                         f"room_num={self._fight.current_room_num} -- node 13/1-8 already "
                         f"finished AND this run's own start ({self._fight._run_start_ci}) "
                         f"is strictly after node 13's order ({_dlg_node13_ci}), so "
                         f"this can't be a genuine node-13 first pass")
        if not removed:
            return
        try:
            pack_args = seri.pack(removed)
            self._fight.push("gs2c_call_scene", {
                "method": "sync_remove_area",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene sync_remove_area for "
                     f"room_num={self._fight.current_room_num} ({len(removed)} area(s): "
                     f"{[r['key'] for r in removed]})")
        except Exception as e:
            self._fight.log(f"[fs] push sync_remove_area failed: {e}")

    # Restores the puzzle state of a dialog room whose puzzle NPCs were spawned and which is not cleared yet.
    def _push_behavior_data_restore(self) -> None:
        try:
            _rk = (self._fight.current_floor_id, self._fight.current_room_num)
            if _rk not in script_settings.DIALOG_ROOMS:
                return
            if _rk in self._fight._cleared_rooms and not self._fight.task_banner._room_in_task_phase(_rk):
                return
            _spawned = self._fight._room_func_npcs.get(_rk) or {}
            if not (set(_spawned) & self._BEHAVIOR_LOADER_PUZZLE_NPC_IDS):
                return
            data = {
                "is_add_npc": True,
                "is_play_timeline": True,
                "is_open_door": False,
                "book": 1,
                "in_puzzle": True,
                "had_add_monster": True,
            }
            self._fight.push("gs2c_call_scene", {
                "method": "behavior_data",
                "pack_args": seri.pack(data),
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene behavior_data (in_puzzle=True) "
                     f"for room_num={self._fight.current_room_num} -- puzzle NPCs "
                     f"previously spawned, room not yet cleared")
        except Exception as e:
            self._fight.log(f"[fs] push behavior_data restore failed: {e}")

    # Replays the obstacles of the room that the sliced log switched on or off.
    def _push_sync_obstacles(self) -> None:
        if (self._fight.current_floor_id is None or self._fight.current_room_num is None
                or not self._fight._log_authoritative):
            return
        _rk = (self._fight.current_floor_id, self._fight.current_room_num)
        _obs = (self._fight._replay_obstacles.get(_rk) or {})
        if not _obs:
            return
        for _o in _obs.values():
            try:
                self._fight.push("gs2c_call_scene", {
                    "method": "actvie_obstacle",
                    "pack_args": seri.pack(_o.get("key"), _o.get("tag"),
                    bool(_o.get("active"))),
                    })
            except Exception as e:
                self._fight.log(f"[fs] push actvie_obstacle {_o} failed: {e}")
        self._fight.log(f"[fs] pushed gs2c_call_scene actvie_obstacle x{len(_obs)} for "
                 f"room_num={self._fight.current_room_num} "
                 f"({[ (o.get('key') or o.get('tag'), o.get('active')) for o in _obs.values() ]})")

    # Replays the platforms of the room that the sliced log moved.
    def _push_sync_plats(self) -> None:
        if (self._fight.current_floor_id is None or self._fight.current_room_num is None
                or not self._fight._log_authoritative):
            return
        _rk = (self._fight.current_floor_id, self._fight.current_room_num)
        _plats = list((self._fight._replay_plats.get(_rk) or {}).values())
        if not _plats:
            return
        try:
            self._fight.push("gs2c_call_scene", {
                "method": "sync_update_plat_moved",
                "pack_args": seri.pack([{"name": p["name"], "anim": p.get("anim")}
                for p in _plats]),
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene sync_update_plat_moved for "
                     f"room_num={self._fight.current_room_num} "
                     f"({[p['name'] for p in _plats]})")
        except Exception as e:
            self._fight.log(f"[fs] push sync_update_plat_moved failed: {e}")

    # Replays the scene effects of the room that the sliced log hid.
    def _push_sync_effect_hidden(self) -> None:
        if (self._fight.current_floor_id is None or self._fight.current_room_num is None
                or not self._fight._log_authoritative):
            return
        _rk = (self._fight.current_floor_id, self._fight.current_room_num)
        _names = sorted(self._fight._replay_effect_hidden.get(_rk) or set())
        if not _names:
            return
        try:
            self._fight.push("gs2c_call_scene", {
                "method": "sync_hide_scene_effect_status_obj",
                "pack_args": seri.pack([{"effect_name": n} for n in _names]),
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene sync_hide_scene_effect_status_obj "
                     f"for room_num={self._fight.current_room_num} ({_names})")
        except Exception as e:
            self._fight.log(f"[fs] push sync_hide_scene_effect_status_obj failed: {e}")

    # Replays the reversible timelines of the room that the sliced log played, jumped to their last frame.
    # `post` picks the ones played after the function module instead of before it.
    def _push_sync_reversible_timelines(self, post: bool = False) -> None:
        if (self._fight.current_floor_id is None or self._fight.current_room_num is None
                or not self._fight._log_authoritative):
            return
        _rk = (self._fight.current_floor_id, self._fight.current_room_num)
        _src = (self._fight._replay_reversible_tl_post if post
                else self._fight._replay_reversible_tl)
        _tls = _src.get(_rk) or {}
        if not _tls:
            return
        for _p in sorted(_tls):
            _meta = _tls[_p] if isinstance(_tls[_p], dict) else {}
            _plat = _meta.get("plat") or ""
            _rewind = _meta.get("rewind") or 0
            try:
                self._fight.push("gs2c_call_scene", {
                    "method": "play_reversible_scene_timeline",
                    "pack_args": seri.pack(_p, _plat, _rewind, True),
                    })
            except Exception as e:
                self._fight.log(f"[fs] push play_reversible_scene_timeline {_p!r} failed: {e}")
        self._fight.log(f"[fs] pushed gs2c_call_scene play_reversible_scene_timeline "
                 f"x{len(_tls)} (to_last_frame, {'post' if post else 'pre'}-func-module) "
                 f"for room_num={self._fight.current_room_num}")

    # Plays, animated and once, the reversible timeline flips that the sliced log recorded since the last room, then forgets them.
    def _push_net_reversible_flips(self) -> None:
        _flips = getattr(self._fight, "_replay_net_flips", None)
        if not _flips or not self._fight._log_authoritative:
            return
        _n = 0
        for _fl in _flips:
            try:
                self._fight.push("gs2c_call_scene", {
                    "method": "play_reversible_scene_timeline",
                    "pack_args": seri.pack(_fl.get("path"), _fl.get("plat") or "",
                    _fl.get("rewind") or 0, False),
                    })
                _n += 1
            except Exception as e:
                self._fight.log(f"[fs] push net-flip {_fl.get('path')!r} failed: {e}")
        self._fight._replay_net_flips = []
        self._fight.log(f"[fs] pushed {_n} net reversible-timeline flip(s) "
                 f"(animated, one-shot) for room_num={self._fight.current_room_num}")

    # Sends the saved visibility of the room's scene objects, except those the scene's entry events manage.
    def _push_sync_sceneobj_visible(self) -> None:
        _rk = (self._fight.current_floor_id, self._fight.current_room_num)
        if _rk in maze_tables.FRESH_ENTRY_ROOMS:
            return
        objs = self._fight._scene_obj_visible.get(_rk) or {}
        if not objs:
            return
        payload = {p: {"visible": bool(v.get("visible")),
                       "is_last_frame": "timeline" in p.lower()}
                   for p, v in objs.items()
                   if not self._sceneobj_onenter_managed(p)}
        if not payload:
            return
        try:
            pack_args = seri.pack(payload)
            self._fight.push("gs2c_call_scene", {
                "method": "sync_save_sceneobj_visible_list",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene sync_save_sceneobj_visible_list "
                     f"for room_num={self._fight.current_room_num} "
                     f"({len(payload)}: {list(payload)})")
        except Exception as e:
            self._fight.log(f"[fs] push sync_save_sceneobj_visible_list failed: {e}")

    # Hides the walls that a cleared room's entry events manage.
    def _push_clear_onenter_managed_walls(self) -> None:
        if (self._fight.current_floor_id is None or self._fight.current_room_num is None):
            return
        if (self._fight.current_floor_id, self._fight.current_room_num) not in self._fight._cleared_rooms:
            return
        slid = self._fight.scene_state._current_scene_logic_id()
        managed = room_index.ENTRY_OBJECTS.get(slid) if slid else None
        if not managed:
            return
        walls = [p for p in managed
                 if any(_tok in p for _tok in script_settings.WALL_NAMES)]
        if not walls:
            return
        payload = {p: {"visible": False, "is_last_frame": False} for p in walls}
        try:
            self._fight.push("gs2c_call_scene", {
                "method": "sync_save_sceneobj_visible_list",
                "pack_args": seri.pack(payload),
                })
            self._fight.log(f"[fs] pushed sync_save_sceneobj_visible_list (cleared-room "
                     f"wall teardown) for room_num={self._fight.current_room_num} "
                     f"({sorted(walls)})")
        except Exception as e:
            self._fight.log(f"[fs] push cleared-room wall teardown failed: {e}")
