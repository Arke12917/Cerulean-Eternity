# What a fight tells the scene about its room when it is entered: stories, replayed events and saved state.

from features.room_scripts import index as room_index, kinds as room_kinds
from features.room_scripts import walk as room_walk
import state_store
from core import seri

from features.room_scripts.fight_npcs import SceneNpcs
from features.room_scripts.fight_vars import SceneVars


# The scene sync of one fight connection.
class SceneSync(SceneNpcs, SceneVars):
    _BEHAVIOR_LOADER_PUZZLE_NPC_IDS = frozenset({101211, 101212, 101213, 101214, 101215, 101216})    # the puzzle NPCs of the dialog rooms

    # `fight` is the fight session whose scene sync this is.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to
        self._first_enter_recorded: set = set()    # the rooms whose first entry was recorded in the run audit; none at the start of a connection
        self._resume_room_load_seen = False    # whether the first scene load of a genuine continue was passed over; not yet at the start

    # Sends the account's story records (room and story ids): those of the sliced log, or the saved ones.
    def _push_story_record(self) -> None:
        if not self._fight.account_id:
            return
        try:
            if self._fight._log_authoritative:
                story_list = [{"room_id": int(rid), "story_id": sid}
                              for rid, sid in (self._fight._replay_story_records or {}).items()]
            else:
                story_list = state_store.get_story_records(self._fight.account_id)
            self._fight.push("gs2c_story_record", {"story_list": story_list})
            self._fight.log(f"[fs] pushed gs2c_story_record ({len(story_list)} record(s)"
                     f"{', sliced' if self._fight._log_authoritative else ''})")
        except Exception as e:
            self._fight.log(f"[fs] push gs2c_story_record failed: {e}")

    # Tells the game where the hero starts in the scene.
    def _push_born_position(self, x: float, y: float, z: float) -> None:
        try:
            self._fight.push("gs2c_born_position", {
                "pos_list": [float(x), float(y), float(z)],
                })
            self._fight.log(f"[fs] pushed gs2c_born_position ({x}, {y}, {z})")
        except Exception as e:
            self._fight.log(f"[fs] push born_position ({x}, {y}, {z}) failed: {e}")

    # Plays the node's entry story that a genuine continue skipped, once, when the scene is entered.
    def _push_node_entry_story(self) -> None:
        _sid = self._fight._resume_entry_story_id
        self._fight._resume_entry_story_id = None
        if not _sid:
            return
        try:
            self._fight.push("gs2c_call_scene", {
                "method": "play_story",
                "pack_args": seri.pack(_sid),
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene play_story (node ChapterNode"
                     f"Story {_sid}) for room_num={self._fight.current_room_num} -- "
                     f"replaying the entry cutscene a genuine Continue skipped")
        except Exception as e:
            self._fight.log(f"[fs] push node entry story {_sid} failed: {e}")

    # Records in the run audit the function modules (chapter 3) that clearing the wave starts, so a resume replays them.
    # Only modules named by a refresh action of an event that has fired are recorded, each once.
    def _record_wave_clear_func_modules(self) -> None:
        try:
            if self._fight.run_audit._audit_scope() != "ch3":
                return
            slid = self._fight.scene_state._current_scene_logic_id()
            evs = room_index.SCENE_EVENTS.get(slid or "")
            if not evs:
                return
            _cens = set()
            for _ei, _ev in enumerate(evs):
                if (slid, _ei) not in self._fight._session_fired_ev:
                    continue
                for _a in room_walk.actions(_ev):
                    if _a.get("Type") != 8:
                        continue
                    _sc = [_a.get("RefreshCfg") or {}]
                    while _sc:
                        _n = _sc.pop()
                        if isinstance(_n, dict):
                            if _n.get("CustomEventName"):
                                _cens.add(_n["CustomEventName"])
                            _sc.extend(_n.values())
                        elif isinstance(_n, list):
                            _sc.extend(_n)
            if not _cens:
                return
            if not hasattr(self._fight, "_wave_fm_recorded"):
                self._fight._wave_fm_recorded = set()
            for _i, _ev in enumerate(evs):
                if _ev.get("Type") != room_kinds.Event.FUNC_MODULE:
                    continue
                _en = _ev.get("EventName")
                if _en and _en in _cens and (slid, _en) not in self._fight._wave_fm_recorded:
                    self._fight._wave_fm_recorded.add((slid, _en))
                    self._fight.run_audit._audit("event", {"ev": _i, "ca": -1})
                    self._fight._session_fired_ev.add((slid, _i))
        except Exception as e:
            self._fight.log(f"[fs] _record_wave_clear_func_modules failed: {e}")

    # Records in the run audit the chapter 3 scene events that fire as it loads: its load events and its first-entry events once.
    # The first load of a genuine continue is skipped, and an event whose variable is not met is left out.
    def _record_scene_load_events(self) -> None:
        try:
            if self._fight.run_audit._audit_scope() != "ch3":
                return
            if (self._fight._run_is_genuine_continue
                    and not getattr(self, "_resume_room_load_seen", False)):
                self._resume_room_load_seen = True
                return
            slid = self._fight.scene_state._current_scene_logic_id()
            evs = room_index.SCENE_EVENTS.get(slid or "")
            if not evs:
                return
            rk = (self._fight.current_floor_id, self._fight.current_room_num)
            _first = rk not in self._first_enter_recorded
            if _first:
                self._first_enter_recorded.add(rk)
            _rv = dict(self._fight.tower_sync_vars or {})
            _rv.update((self._fight.room_sync_vars or {}).get(rk) or {})
            for _i, _ev in enumerate(evs):
                _t = _ev.get("Type")
                if not (_t == 1 or (_t == 0 and _first)):
                    continue
                _cv = _ev.get("ConditionVariable") or ""
                if _cv:
                    _set = bool(_rv.get(_cv)) or _cv in (self._fight._forever_vars.get(rk) or set())
                    if bool(_ev.get("IsNotCondition")) == _set:
                        continue
                self._fight.run_audit._audit("event", {"ev": _i, "ca": -1})
        except Exception as e:
            self._fight.log(f"[fs] _record_scene_load_events failed: {e}")

    # Runs again the function modules a resume had to recover after a wave, once, and forgets them.
    def _push_rerun_func_modules(self) -> None:
        _names = getattr(self._fight, "_replay_rerun_func_modules", None)
        if not _names:
            return
        for _name in _names:
            try:
                self._fight.push("gs2c_call_scene", {
                    "method": "run_func_module",
                    "pack_args": seri.pack(_name),
                    })
                self._fight.log(f"[fs] pushed gs2c_call_scene run_func_module({_name!r}) "
                         f"-- post-wave chain recovery for room_num="
                         f"{self._fight.current_room_num}")
            except Exception as e:
                self._fight.log(f"[fs] push run_func_module({_name!r}) failed: {e}")
        self._fight._replay_rerun_func_modules = []

    # Records the scene object visibility that a room's first-entry events set, which the client never echoes back.
    # Only chapters 1 and 2, and only on a room's first entry, and nothing already known is replaced.
    def _seed_first_enter_sceneobj_visible(self, rk: tuple) -> None:
        if self._fight.run_audit._audit_scope() not in ("ch1", "ch2"):
            return
        if not bool((self._fight.room_sync_vars.get(rk) or {}).get("first_enter")):
            return
        slid = self._fight.scene_state._current_scene_logic_id(rk[0], rk[1])
        evs = room_index.SCENE_EVENTS.get(slid or "") or []
        have = self._fight._scene_obj_visible.get(rk) or {}
        seeded = {}
        for e in evs:
            if e.get("Type") not in (0, 1):
                continue
            if e.get("ConditionVariable"):
                continue
            for a in room_walk.actions(e):
                if a.get("Type") != room_kinds.Action.SET_SCENE_OBJ_VISIBLE:
                    continue
                name = a.get("ObjName")
                if not name or name in have or name in seeded:
                    continue
                seeded[name] = {"visible": bool(a.get("Visible"))}
        if seeded:
            self._fight._scene_obj_visible.setdefault(rk, {}).update(seeded)
            self._fight.log(f"[fs] seeded {len(seeded)} first-enter-only scene-obj "
                     f"visibility toggle(s) for room {rk} (never echoed by "
                     f"the client -- IsAutoSave=false): {sorted(seeded)}")

    # Plays again the timelines a room's first-entry events load, which the client never echoes back.
    # Only chapters 1 and 2, and only on a room's first entry, each timeline once.
    def _push_first_enter_load_prefabs(self, rk: tuple) -> None:
        if self._fight.run_audit._audit_scope() not in ("ch1", "ch2"):
            return
        if not bool((self._fight.room_sync_vars.get(rk) or {}).get("first_enter")):
            return
        slid = self._fight.scene_state._current_scene_logic_id(rk[0], rk[1])
        evs = room_index.SCENE_EVENTS.get(slid or "") or []
        if not hasattr(self, "_load_prefab_pushed"):
            self._load_prefab_pushed: set = set()
        pushed = []
        for e in evs:
            if e.get("Type") not in (0, 1):
                continue
            for a in room_walk.actions(e):
                if a.get("Type") != room_kinds.Action.LOAD_PREFAB:
                    continue
                name = a.get("TimelineName")
                if not name or (rk, name) in self._load_prefab_pushed:
                    continue
                self._load_prefab_pushed.add((rk, name))
                try:
                    self._fight.push("gs2c_call_scene", {
                        "method": "play_simple_timeline",
                        "pack_args": seri.pack(name, bool(a.get("IsPlay", True))),
                        })
                    pushed.append(name)
                except Exception as e2:
                    self._fight.log(f"[fs] push play_simple_timeline({name!r}) "
                             f"failed: {e2}")
        if pushed:
            self._fight.log(f"[fs] re-issued {len(pushed)} first-enter-only "
                     f"LOAD_PREFAB(s) for room {rk} (never echoed by the "
                     f"client -- purely local action): {pushed}")

    # Plays story `story_id` in the scene.
    def _push_play_story(self, story_id: int) -> None:
        try:
            pack_args = seri.pack(story_id, None)
            self._fight.push("gs2c_call_scene", {
                "method": "play_story",
                "pack_args": pack_args,
                })
            self._fight.log(f"[fs] pushed gs2c_call_scene play_story (story_id={story_id})")
        except Exception as e:
            self._fight.log(f"[fs] push play_story ({story_id}) failed: {e}")
