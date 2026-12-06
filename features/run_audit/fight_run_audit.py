# The run audit of a fight: the log of what happened in a chapter run, and the rebuilding of the run from it.

from typing import Optional
import time

from features.story_data import chapter2 as story_ch2, chapter3 as story_ch3
from features.story_mazes import data as maze_tables
from features.fight_rooms import data as fight_rooms
from features.chapter_nodes import data as chapter_nodes
from features.room_scripts import chains as room_chains, data as script_settings
from features.room_scripts import index as room_index, kinds as room_kinds
from features.room_scripts import walk as room_walk
import state_store


# Marks a floor, room or node argument of `_audit` that was not given: None is a real value (no node), so it cannot mean that.
_AUDIT_STAMP = object()


# Whether the log slice `events` shows the room finished, or the account has it cleared.
# A resume treats such a room as done even when its own events were left out of the slice.
def _room_has_real_progress_in_slice(events, floor_id, room_num, account_id: Optional[str] = None) -> bool:
    for _e in events:
        if (_e.get("f") == floor_id and _e.get("r") == room_num
                and _e.get("k") == "node_finished"):
            return True
    if account_id and (floor_id, room_num) in state_store.get_cleared_room_keys(account_id):
        return True
    return False


# The kinds of rows of a shared first room that a multi-node floor replays, when the room's owner node wrote them.
_FC_FIRST_ROOM_KEEP_KINDS = frozenset({
    "area_removed", "scene_obj", "server_save_npc",
    "effect_status", "plat",
})


# The kinds of rows of a room that are dropped when a trigger chain was interrupted, so the client runs it again.
_CHAIN_ROLLBACK_DROP_KINDS = frozenset({
    "npc_spawn", "npc_interact", "scene_obj", "area_removed", "obstacle",
    "plat", "effect_status", "wave_kill", "server_save_npc",
    "reversible_timeline", "appoint_tp", "func_module", "event",
    "chest_placed",
})


# What a replay of the run log has found so far: the steps of the replay each read some of it and add to it.
class ReplayState:
    # Starts with nothing found: empty collections where the replay adds to one, and None for the single values it sets.
    def __init__(self) -> None:
        self.scope = None    # the chapter whose run log is replayed ('ch1', 'ch2' or 'ch3'), which decides how the log is read
        self.events = None    # the rows of the account's run log for that chapter, oldest first
        self.last_marker_idx = None    # position of the last row that entered a node, where the current run's rows start; -1 when there is none
        self.run_start_node = None    # the node the current run started in, from the last node-entry row
        self.run_current_node = None    # the node the run is in now, which can be later than the one it started in
        self.revert_rk = None    # (floor, room) of the room whose last entry is dropped as half-finished, or None
        self.revert_entry_idx = None    # position of that entry's row in the log; the rows from there on belong to the dropped entry
        self.revert_entry_node = None    # the node of that entry row, which tells the entry of a shared room apart
        self.rr_owner = None    # the node that owns the revert room in chapter 1 or 2, or None when it is shared
        self.ch3_fc_first_mark_passed = None    # whether the shared first room of a multi-node floor counts as passed, as its entry story cannot play again
        self.ch3_fc_first_owner = None    # the earlier node that owns the first room of the current multi-node floor, or None
        self.ch3_fc_first_rk = None    # (floor, room) of the first room of the current multi-node floor, or None
        self.ch3_fc_sm = None    # the scene map of the floor the current chapter 3 node is on, or None
        self.start_ci = None    # the place of the run's start node in the node order; rows of earlier nodes are history
        self.resumed_rk = None    # (floor, room) of the room the player was last in, before any entry is dropped
        self.slid_cache: dict = {}    # the scene logic id found for each room, so every room is looked up once
        self.behavior_loader_protected_interacts: set = set()    # NPC talks of earlier nodes that a resume keeps, even in a room that never cleared
        self.chain_drop_from_idx = None    # position in the log from which the resumed room's rows are dropped, or None
        self.chain_drop_rk = None    # (floor, room) of the room whose rows are dropped because a trigger chain was interrupted, or None
        self.chain_task_from = None    # the battle task the interrupted chain started from, which the run goes back to, or None
        self.fm_seen: set = set()    # rooms in which a function module already ran, so that later timelines of the room count as after it
        self.post_marker_areas: dict = {}    # areas removed after the node was entered, by room, which a fresh start of the node puts back
        self.prem_hazard_finished_rk = None    # chapter 2 rooms that finish early and did finish, which count as cleared
        self.revert_room_id = None    # the room id of the dropped entry, whose story records are dropped too, or None
        self.n_total = 0    # how many rows of the log were in the slice, for the summary
        self.r_appoint_tp: dict = {}    # the doors that room scripts opened, by room: direction to door name
        self.r_areas: dict = {}    # the areas removed in each room, which are removed again
        self.r_cleared: set = set()    # the rooms that were cleared, which stay cleared
        self.r_effect_hidden: dict = {}    # the effects hidden in each room
        self.r_events: dict = {}    # the room events that fired, by room: (event, action) pairs
        self.r_forever: dict = {}    # the variables that last for good, by room
        self.r_interacted: set = set()    # the NPCs talked to, as (floor, room, NPC id)
        self.r_maze_progress: dict = {}    # the maze progress count of each room
        self.r_npcs: dict = {}    # the functional NPCs that spawned, by room
        self.r_objs: dict = {}    # the scene objects shown or hidden, by room
        self.r_obstacles: dict = {}    # the obstacles switched on or off, by room
        self.r_plats: dict = {}    # the platforms moved, by room
        self.r_reversible_tl: dict = {}    # the reversible timelines to play again, by room
        self.r_reversible_tl_post: dict = {}    # the reversible timelines that played after a function module, by room
        self.r_room: dict = {}    # the room variables, by room
        self.r_rtl_leaf: dict = {}    # how many times each plain timeline of a chapter 3 room played
        self.r_server_save_npc: dict = {}    # the NPCs the server saved, by room
        self.r_story: dict = {}    # the stories recorded, by room id
        self.r_tower: dict = {}    # the tower variables
        self.r_wave_kill: dict = {}    # the waves killed so far, by room
        self.last_pos = None    # (floor, room) of the last room entered in the slice, or None
        self.r_task = None    # the battle task the log ended on, or None
        self.rwk = None    # the waves killed in the last room, or None


# What the rollback has found about the room's trigger chains: the node's rows, the fired events and the chains judged.
class ChainScan:
    # Starts with nothing found: empty collections where the steps add to one, and None for the single values they set.
    def __init__(self) -> None:
        self.target_node = None    # the node whose rows count as the room's own: the one the room resolves to, else the node the run is in
        self.room_events = None    # the scene events of the room, or None when it has none
        self.logic_id = None    # the scene logic id of the room, which names its events
        self.fired = None    # the numbers of the events that fired
        self.node_chests: set = set()    # the ids of the chests placed in the node
        self.node_timelines: set = set()    # the keys of the reversible timelines the node played
        self.node_saved_npcs: set = set()    # the names of the NPCs the server saved in the node
        self.chains: list = []    # (position of its row, position to drop from, whether it ran to its end) for each chain judged
        self.fired_rows = None    # (position, row) of each event row of the room that fired in the slice
        self.node_has_door = False    # whether a room script opened a door in the node
        self.opened_boxes = None    # the ids of the chests the account opened, in chapter 2; none elsewhere
        self.waves_dead = None    # whether the waves that the fired events start are all dead
        self.cleared = None    # whether the room already ran to completion in the slice


# What is known of one fired chain while it is judged: its event, the events it runs and whether it ran to its end.
class ChainLink:
    # Starts with nothing found: empty collections where the steps add to one, and None for the single values they set.
    def __init__(self) -> None:
        self.members = None    # the events that the chain runs
        self.terminals = None    # the events that end the chain
        self.config = None    # the scene config of that event
        self.has_opened_chest = None    # whether the chain adds a chest the account already opened
        self.sealed = None    # whether the chain ran to its end
        self.action_index = None    # the number of the condition action that fired it, or None
        self.event_index = None    # the number of the event that fired
        self.payload = None    # the payload of the event row
        self.drop_at = None    # the position of the row to drop from


# The run audit behaviour of one fight connection.
class RunAudit:
    # `fight` is the fight session whose run audit this is.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to
        self._ch3_fc_node_rooms: set = set()    # the (scene map, room) pairs of a multi-node chapter 3 floor that the current node walks again; none at the start
        self._run_start_node = None    # the node the run's replay found the player in, which the node exits read; None until a replay ran

    # Tells which chapter's run log the fight writes to: chapter 2 or 3 by node, chapter 1 outside a stage, else none.
    def _audit_scope(self) -> Optional[str]:
        if self._fight._ch2_node_id:
            return "ch2"
        if self._fight._ch3_node_id:
            return "ch3"
        if self._fight.current_point_id is not None:
            return None
        return "ch1"

    # Appends one event to the account's run log, stamped with the current room and node unless they are given.
    # `kind` is the event's kind and `payload` its data; `floor_id`, `room_num` and `node_id` replace the stamp.
    # A failed write is logged and never stops the fight.
    def _audit(self, kind: str, payload: Optional[dict] = None, floor_id=_AUDIT_STAMP, room_num=_AUDIT_STAMP,
               node_id=_AUDIT_STAMP) -> None:
        if not self._fight.account_id:
            return
        scope = self._audit_scope()
        if scope is None:
            return
        f = self._fight.current_floor_id if floor_id is _AUDIT_STAMP else floor_id
        r = self._fight.current_room_num if room_num is _AUDIT_STAMP else room_num
        if node_id is not _AUDIT_STAMP:
            pass
        else:
            node_id = (self._fight._ch1_node_id if scope == "ch1"
                       else self._fight._ch2_node_id if scope == "ch2"
                       else self._fight._ch3_node_id)
        try:
            state_store.append_run_audit(self._fight.account_id, kind, f, r, payload,
                                         scope=scope, node_id=node_id)
        except Exception as e:
            self._fight.log(f"[fs] _audit({kind!r}) failed: {e}")

    # Logs the room script events that an action of the player fires: every event of `ev_type` whose actions match.
    # `match` names what was done (the module, the NPC, the hit); the log lets a resumed run play the events again.
    def _audit_event_fired(self, ev_type: int, **match) -> None:
        try:
            if self._audit_scope() not in ("ch1", "ch2", "ch3"):
                return
            slid = self._fight.scene_state._current_scene_logic_id()
            evs = room_index.SCENE_EVENTS.get(slid or "")
            if not evs:
                return
            cfg_key, arg_key = script_settings.EVENT_MATCH_FIELDS.get(ev_type, (None, None))
            want = match.get(arg_key) if arg_key else None
            for ei, ev in enumerate(evs):
                if ev.get("Type") != ev_type:
                    continue
                if ev_type == room_kinds.Event.FUNC_MODULE:
                    if ev.get("EventName") == match.get("event_name"):
                        if not hasattr(self._fight, "_wave_fm_recorded"):
                            self._fight._wave_fm_recorded = set()
                        _fk = (slid, ev.get("EventName"))
                        if _fk not in self._fight._wave_fm_recorded:
                            self._fight._wave_fm_recorded.add(_fk)
                            self._audit("event", {"ev": ei, "ca": -1})
                            self._fight._session_fired_ev.add((slid, ei))
                    continue
                for ci, ca in enumerate(ev.get("ConditionActions") or []):
                    if cfg_key is not None and ca.get(cfg_key) != want:
                        continue
                    if (ev_type == room_kinds.Event.ON_HIT_NPC
                            and match.get("hit_type") is not None
                            and "HitType" in ca
                            and ca.get("HitType") != match.get("hit_type")):
                        continue
                    self._audit("event", {"ev": ei, "ca": ci})
                    self._fight._session_fired_ev.add((slid, ei))
        except Exception as e:
            self._fight.log(f"[fs] _audit_event_fired({ev_type}, {match}) failed: {e}")

    # Whether the account's run log holds a real record of this chapter, which a resume trusts over saved rooms.
    def _has_authoritative_log(self) -> bool:
        scope = self._audit_scope()
        if scope not in ("ch1", "ch2", "ch3") or not self._fight.account_id:
            return False
        try:
            for e in state_store.read_run_audit(self._fight.account_id, scope):
                if e.get("k") == "node" and (e.get("p") or {}).get("event") == "enter":
                    return True
                if e.get("k") != "node" and e.get("n") is not None:
                    return True
        except Exception:
            pass
        return False

    # Rebuilds the state of the run from its log when the fight starts: cleared rooms, variables, NPCs, scene objects.
    # Only the log's slice of the current run is read.
    def _replay_run_audit(self) -> None:
        st = ReplayState()
        st.scope = self._audit_scope()
        if st.scope is None:
            return
        self._replay_morph_entry(st)
        st.events = state_store.read_run_audit(self._fight.account_id, st.scope)
        if not st.events:
            return
        self._replay_find_run_start(st)
        self._replay_find_current_node(st)
        self._replay_floor_cumulative(st)
        self._replay_fresh_entry(st)
        self._replay_find_last_room(st)
        self._replay_genuine_continue(st)
        self._replay_entry_owner(st)
        self._replay_skip_reentry(st)
        self._replay_skip_cleared_visit(st)
        self._replay_revert_room_id(st)
        self._replay_chain_rollback(st)
        self._replay_premature_finished(st)
        self._replay_walk_events(st)
        self._replay_event_effects(st)
        self._replay_net_flips(st)
        self._replay_backfill_cleared(st)
        self._replay_apply_cleared(st)
        self._replay_apply_variables(st)
        self._replay_room_story(st)
        self._replay_settle_first_enter(st)
        self._replay_first_room_areas(st)
        self._replay_ambush_areas(st)
        self._replay_publish(st)
        self._replay_task(st)
        self._replay_first_room_position(st)
        self._replay_wave_and_maze(st)
        self._replay_post_wave(st)
        self._replay_log_summary(st)

    # Gives a chapter 3 node that sits on a multi-node floor its first look, before the log is read.
    def _replay_morph_entry(self, st: ReplayState) -> None:
        _ch3_fc_sm0 = (story_ch3.STORY.node_floors.get(self._fight._ch3_node_id) or {}
                       ).get("scene_map") if st.scope == "ch3" else None
        if st.scope == "ch3" and _ch3_fc_sm0 in story_ch3.MORPH_FLOORS:
            self._fight._ch3_floor_cumulative = True
            self._fight._ch3_fc_entry = self._fight._ch3_node_id
            _fi0 = story_ch3.STORY.node_floors.get(self._fight._ch3_node_id) or {}
            if (chapter_nodes._ch3_shared_first_room_pred(self._fight._ch3_node_id) is not None
                    and _fi0.get("scene_map") is not None
                    and _fi0.get("first_room_num") is not None):
                _frk0 = (_fi0["scene_map"], _fi0["first_room_num"])
                self._fight.room_sync_vars.setdefault(_frk0, {})["first_enter"] = True
                _sl0 = self._fight.scene_state._current_scene_logic_id(*_frk0)
                _sk0 = room_index.SETTLE_AREAS.get(_sl0 or "") or ()
                if _sk0:
                    _lst0 = self._fight._replay_removed_areas.setdefault(_frk0, [])
                    _have0 = {(_a.get("key"), _a.get("tag")) for _a in _lst0}
                    for _k0 in sorted(_sk0):
                        if (_k0, None) not in _have0:
                            _lst0.append({"key": _k0, "tag": None})
            if self._fight._run_is_genuine_continue:
                _fcns = (story_ch3.STORY.nodes.get(self._fight._ch3_node_id) or {}
                         ).get("chapter_node_story")
                self._fight._resume_entry_story_id = (
                    _fcns if isinstance(_fcns, int) and _fcns > 0 else None)
            self._fight.log(f"[fs] ch3 node {self._fight._ch3_node_id} is on a multi-node "
                     f"floor -- FLOOR-CUMULATIVE resume: re-walk from its first "
                     f"room, reconstruct only prior nodes' IsSaveState:true "
                     f"state; entry-story to replay = {self._fight._resume_entry_story_id}")

    # The place of node `n` in the order of the nodes: its chain index in chapter 1, the node itself elsewhere.
    def _replay_node_order(self, st: ReplayState, n: Optional[int]) -> Optional[int]:
        if n is None:
            return None
        return chapter_nodes.NODE_CHAIN_INDEX.get(n) if st.scope == "ch1" else n

    # Finds where the current run started: the last time the log entered a node, and that node.
    def _replay_find_run_start(self, st) -> None:
        st.last_marker_idx = -1
        st.run_start_node = None
        for _i, _e in enumerate(st.events):
            if _e.get("k") == "node" and (_e.get("p") or {}).get("event") == "enter":
                st.last_marker_idx = _i
                st.run_start_node = _e.get("n")
        st.start_ci = self._replay_node_order(st, st.run_start_node)

    # Finds the node the run is in now: the last node or room the log shows after the run started.
    def _replay_find_current_node(self, st) -> None:
        st.run_current_node = st.run_start_node
        for _j in range(len(st.events) - 1, st.last_marker_idx, -1):
            _je = st.events[_j]
            if _je.get("k") == "node":
                _jn = (_je.get("p") or {}).get("node_id") or _je.get("n")
                if _jn is not None:
                    st.run_current_node = _jn
                break
            if _je.get("k") == "enter_room" and _je.get("n") is not None:
                if st.scope in ("ch1", "ch2"):
                    _rf, _rr = _je.get("f"), _je.get("r")
                    _rd = fight_rooms.MAP_CONNECT.get(_rf, {}).get(_rr)
                    _rlid = _rd["logic_num"] if _rd else None
                    if (_rlid in room_index.CONTINUE_ROOMS
                            and not _room_has_real_progress_in_slice(
                                st.events, _rf, _rr, self._fight.account_id)):
                        continue
                st.run_current_node = _je.get("n")
                break
        self._run_start_node = st.run_current_node
        self._fight._run_start_ci = self._replay_node_order(st, st.run_current_node)

    # Prepares a chapter 3 node on a multi-node floor: its rooms, its first room and the story to play on entry.
    # `st` is the replay state being built, which receives the floor's rooms and first room.
    # Such a floor is walked again from its first room and only the earlier nodes are rebuilt, so the replay needs this set-up.
    def _replay_floor_cumulative(self, st) -> None:
        st.ch3_fc_sm = ((story_ch3.STORY.node_floors.get(st.run_current_node) or {}).get("scene_map")
                      if st.scope == "ch3" and st.run_current_node is not None else None)
        self._fight._ch3_floor_cumulative = (
            st.scope == "ch3" and st.ch3_fc_sm in story_ch3.MORPH_FLOORS)
        st.ch3_fc_first_rk = None
        st.ch3_fc_first_owner = None
        st.ch3_fc_first_mark_passed = False
        if self._fight._ch3_floor_cumulative:
            self._fight._ch3_fc_entry = st.run_current_node
            _fci = story_ch3.STORY.node_floors.get(st.run_current_node) or {}
            _fc_lo, _fc_hi = _fci.get("first_room_id"), _fci.get("last_room_id")
            if _fc_lo and _fc_hi:
                _fc_lo, _fc_hi = min(_fc_lo, _fc_hi), max(_fc_lo, _fc_hi)
                self._ch3_fc_node_rooms = {
                    (st.ch3_fc_sm, _rn)
                    for _rn, _rd in (fight_rooms.MAP_CONNECT.get(st.ch3_fc_sm, {}) or {}).items()
                    if _fc_lo <= (_rd or {}).get("logic_num", -1) <= _fc_hi
                }
            _fc_frn = _fci.get("first_room_num")
            if _fc_frn is not None:
                st.ch3_fc_first_rk = (st.ch3_fc_sm, _fc_frn)
            st.ch3_fc_first_owner = chapter_nodes._ch3_shared_first_room_pred(st.run_current_node)
            st.ch3_fc_first_mark_passed = False
            if st.ch3_fc_first_owner is not None and st.ch3_fc_first_rk is not None:
                _ffr_ln = ((fight_rooms.MAP_CONNECT.get(st.ch3_fc_first_rk[0], {}) or {})
                           .get(st.ch3_fc_first_rk[1]) or {}).get("logic_num")
                _ffr_ev = fight_rooms.ROOM_EVENTS.get(_ffr_ln) if _ffr_ln is not None else None
                _ffr_fct = (_ffr_ev or {}).get("finish_condition_types") or {}
                _ffr_slid = (_ffr_ev or {}).get("scene_logic_id")
                if ((_ffr_fct.get("7") or _ffr_fct.get(7))
                        and not room_index.SETTLE_AREAS.get(_ffr_slid or "")):
                    st.ch3_fc_first_mark_passed = True
                    self._fight.log(f"[fs] run-audit slice-replay: shared first room "
                             f"{st.ch3_fc_first_rk} finish is a non-area STORY_BEGIN "
                             f"-- reconstructing it as PASSED (predecessor "
                             f"{st.ch3_fc_first_owner} cleared it; a fresh "
                             f"{st.run_current_node} entry can't re-fire the story)")
            self._fight._resume_entry_story_id = None
            if self._fight._run_is_genuine_continue:
                _cns = (story_ch3.STORY.nodes.get(st.run_current_node) or {}).get("chapter_node_story")
                if isinstance(_cns, int) and _cns > 0:
                    self._fight._resume_entry_story_id = _cns
            self._fight.log(f"[fs] run-audit slice-replay: node {st.run_current_node} "
                     f"(run started at {st.run_start_node}) is on a multi-node ch3 "
                     f"floor -- FLOOR-CUMULATIVE: re-walk from first room "
                     f"{st.ch3_fc_first_rk}, reconstruct prior nodes only "
                     f"(rooms {sorted(self._ch3_fc_node_rooms)} re-walk); "
                     f"entry-story={self._fight._resume_entry_story_id}")

    # Notes whether the node was entered just now, with nothing logged after it, and when.
    def _replay_fresh_entry(self, st) -> None:
        self._fight._fresh_node_entry = (st.last_marker_idx == len(st.events) - 1)
        self._fight._fresh_entry_ts = time.time()

    # Finds the room the player was last in, which a resume may have to drop the entry of.
    def _replay_find_last_room(self, st) -> None:
        st.revert_rk = None
        st.revert_entry_idx = None
        for _i2 in range(len(st.events) - 1, -1, -1):
            _e2 = st.events[_i2]
            if _e2.get("k") == "enter_room":
                _f2, _r2 = _e2.get("f"), _e2.get("r")
                if _f2 is not None and _r2 is not None:
                    st.revert_rk = (_f2, _r2)
                    st.revert_entry_idx = _i2
                break
        st.resumed_rk = st.revert_rk

    # A genuine Continue keeps the room's own events, except in a room that the game itself replays fresh.
    def _replay_genuine_continue(self, st: ReplayState) -> None:
        if self._fight._run_is_genuine_continue:
            _revert_prem_rid = (
                story_ch2.STORY.map_connect.get(st.revert_rk[0], {}).get(st.revert_rk[1], {}).get("logic_num")
                if st.revert_rk is not None else None)
            if _revert_prem_rid in story_ch2.PREMATURE_FINISH_ROOMS:
                self._fight.log(f"[fs] run-audit slice-replay: genuine Continue resume, "
                         f"but room {st.revert_rk} (room_id={_revert_prem_rid}) is a "
                         f"_CH2_PREMATURE_FINISH_HAZARD_ROOMS member -- its own "
                         f"on-enter content is room-scoped (not the node's "
                         f"chapter_node_story), and the client DOES still "
                         f"replay it fresh on Continue -- keeping the normal "
                         f"revert-this-entry drop for this room only")
            else:
                self._fight.log(f"[fs] run-audit slice-replay: genuine Continue resume -- "
                         f"no BLANKET revert-this-entry (the scoped interrupted-"
                         f"chain rollback below handles half-finished morphs)")
                st.revert_rk = None
                st.revert_entry_idx = None

    # Whether `rk` is a chapter 2 room that finishes early and has not finished yet.
    def _replay_prem_hazard_not_yet_done(self, st, rk) -> bool:
        _lid = story_ch2.STORY.map_connect.get(rk[0], {}).get(rk[1], {}).get("logic_num") \
            if rk is not None else None
        if _lid not in story_ch2.PREMATURE_FINISH_ROOMS:
            return False
        return not any(e.get("k") == "node_finished"
                        and (e.get("f"), e.get("r")) == rk for e in st.events)

    # Finds the chapter that owns the last room and the node of its entry.
    def _replay_entry_owner(self, st: ReplayState) -> None:
        _rr_scope = self._audit_scope()
        st.rr_owner = (fight_rooms.CH1_OWNERS.get((st.revert_rk[0], st.revert_rk[1])) if st.revert_rk and _rr_scope == "ch1"
                     else fight_rooms.CH2_OWNERS.get((st.revert_rk[0], st.revert_rk[1])) if st.revert_rk and _rr_scope == "ch2"
                     else None)
        st.revert_entry_node = (st.events[st.revert_entry_idx].get("n")
                               if st.revert_entry_idx is not None else None)

    # Keeps all of a visit's events when the room was already entered earlier in the history.
    def _replay_skip_reentry(self, st: ReplayState) -> None:
        if (st.revert_rk is not None and not self._replay_prem_hazard_not_yet_done(st, st.revert_rk)
                and any(
                e.get("k") == "enter_room" and (e.get("f"), e.get("r")) == st.revert_rk
                and (st.rr_owner is None or e.get("n") == st.revert_entry_node)
                for e in st.events[:st.revert_entry_idx])):
            self._fight.log(f"[fs] run-audit slice-replay: {st.revert_rk} was already "
                     f"entered earlier this history -- this is a RE-entry, not "
                     f"a first visit -- skipping revert-this-entry (keeping "
                     f"all of this visit's events)")
            st.revert_rk = None
            st.revert_entry_idx = None

    # Keeps all of a visit's events when the room already ran to completion in that visit.
    def _replay_skip_cleared_visit(self, st: ReplayState) -> None:
        if (st.revert_rk is not None and not self._replay_prem_hazard_not_yet_done(st, st.revert_rk)
                and any(
                e.get("k") == "room_cleared" and (e.get("f"), e.get("r")) == st.revert_rk
                for e in st.events[st.revert_entry_idx:])):
            self._fight.log(f"[fs] run-audit slice-replay: {st.revert_rk} already ran to "
                     f"genuine completion (room_cleared) in this same visit -- "
                     f"not half-finished, skipping revert-this-entry (keeping "
                     f"all of this visit's events)")
            st.revert_rk = None
            st.revert_entry_idx = None

    # Finds the room id of the entry to drop and says so in the log.
    def _replay_revert_room_id(self, st: ReplayState) -> None:
        st.revert_room_id = None
        if st.revert_rk:
            _rrd = (fight_rooms.MAP_CONNECT.get(st.revert_rk[0], {}) or {}).get(st.revert_rk[1])
            st.revert_room_id = _rrd["logic_num"] if _rrd else None
            self._fight.log(f"[fs] run-audit slice-replay: revert-this-entry -- {st.revert_rk} "
                     f"(room_id {st.revert_room_id}), dropping its own events at/after "
                     f"idx {st.revert_entry_idx} (this entry's story / func NPCs / custom "
                     f"vars / areas / scene-objs); earlier visits + cleared status + "
                     f"forever vars + task + chests kept")

    # Whether event `evt` at position `idx` belongs to the part of the log that the resume rebuilds the state from.
    # `st` is the replay state, which holds the log's markers and the node order.
    def _replay_in_slice(self, st, idx, evt):
        if self._fight._ch3_floor_cumulative:
            _ef, _er, _en = evt.get("f"), evt.get("r"), evt.get("n")
            if _ef == st.ch3_fc_sm:
                if (st.ch3_fc_first_owner is not None
                        and st.ch3_fc_first_rk is not None
                        and (_ef, _er) == st.ch3_fc_first_rk):
                    if _en != st.ch3_fc_first_owner:
                        return False
                    _k = evt.get("k")
                    if _k == "room_cleared":
                        return st.ch3_fc_first_mark_passed
                    if _k == "scene_var":
                        _p = evt.get("p") or {}
                        return (_p.get("name") == "first_enter"
                                or _p.get("kind") == "forever")
                    return _k in _FC_FIRST_ROOM_KEEP_KINDS
                _own = (story_ch3.room_owner(_ef, _er)
                        if _er is not None else None)
                if _own is None or _own >= self._fight._ch3_fc_entry:
                    return False
                if _en is not None and _en != _own:
                    return False
                return True
            if idx > st.last_marker_idx:
                return True
            if st.start_ci is None:
                return True
            o = self._replay_node_order(st, _en)
            if o is None:
                return True
            return o < st.start_ci
        if idx > st.last_marker_idx:
            return True
        if st.start_ci is None:
            return True
        o = self._replay_node_order(st, evt.get("n"))
        if o is None:
            return True
        if o < st.start_ci:
            return True
        if self._audit_scope() == "ch2" and evt.get("k") == "scene_var":
            _civ_name = (evt.get("p") or {}).get("name")
            if _civ_name is not None and str(_civ_name).isdigit():
                _civ_opened = set(state_store.get_opened_box_ids(self._fight.account_id)) \
                    if self._fight.account_id else set()
                if int(_civ_name) in _civ_opened:
                    return True
        return False

    # Finds the room's trigger chains that a genuine Continue interrupted, and from where its rows are dropped to run them again.
    def _replay_chain_rollback(self, st: ReplayState) -> None:
        scan = ChainScan()
        st.chain_drop_rk = None
        st.chain_drop_from_idx = None
        if not (self._fight._run_is_genuine_continue and st.resumed_rk is not None
                and self._audit_scope() in ("ch1", "ch2", "ch3")
                and not self._fight._ch3_floor_cumulative):
            return
        self._chain_room(st, scan)
        self._chain_room_cleared(st, scan)
        if not (scan.room_events and not scan.cleared):
            return
        self._chain_fired_events(st, scan)
        self._chain_waves_dead(st, scan)
        self._chain_node_rows(st, scan)
        self._chain_judge(st, scan)
        self._chain_drop_interrupted(st, scan)

    # Finds the room's scene events and the node whose rows count as the room's own.
    def _chain_room(self, st, scan) -> None:
        scan.logic_id = self._fight.scene_state._current_scene_logic_id(st.resumed_rk[0], st.resumed_rk[1])
        scan.room_events = room_index.SCENE_EVENTS.get(scan.logic_id or "")
        scan.target_node = self._fight.node_exits._resolve_effective_node(
            self._audit_scope(), st.resumed_rk[0], st.resumed_rk[1])
        if scan.target_node is None:
            scan.target_node = st.run_current_node

    # Whether row `e` at position `i` is in the slice, in the last room entered, under the node that room resolves to.
    def _chain_node_row(self, st: ReplayState, scan: ChainScan, i: int, e: dict) -> bool:
        return (self._replay_in_slice(st, i, e)
                and (e.get("f"), e.get("r")) == st.resumed_rk
                and e.get("n") == scan.target_node)

    # Says whether the room already ran to completion in the slice, where the rollback has nothing to do.
    def _chain_room_cleared(self, st, scan) -> None:
        scan.cleared = any(
            e.get("k") == "room_cleared" and self._chain_node_row(st, scan, i, e)
            for i, e in enumerate(st.events))
        _prem_rid = story_ch2.STORY.map_connect.get(st.resumed_rk[0], {}).get(
            st.resumed_rk[1], {}).get("logic_num")
        if _prem_rid in story_ch2.PREMATURE_FINISH_ROOMS:
            scan.cleared = any(
                e.get("k") == "node_finished" and self._chain_node_row(st, scan, i, e)
                for i, e in enumerate(st.events))

    # Collects the rows of the room's events that fired in the slice, and which events they were.
    def _chain_fired_events(self, st, scan) -> None:
        scan.fired_rows = [(i, e) for i, e in enumerate(st.events)
                    if e.get("k") == "event" and self._chain_node_row(st, scan, i, e)]
        scan.fired = set()
        for _i, _e in scan.fired_rows:
            _ev_i = (_e.get("p") or {}).get("ev")
            if _ev_i is not None:
                scan.fired.add(_ev_i)

    # Says whether the waves that the fired events start are all dead, or the room's door opened after them.
    def _chain_waves_dead(self, st, scan) -> None:
        _wk_max = max((int((e.get("p") or {}).get("count") or 0)
                       for i, e in enumerate(st.events)
                       if e.get("k") == "wave_kill" and self._chain_node_row(st, scan, i, e)),
                      default=0)
        _has_post_wave = bool(room_index.POST_WAVE_MODULES.get(scan.logic_id or ""))
        if _has_post_wave:
            scan.waves_dead = any(e.get("k") == "appoint_tp" and self._chain_node_row(st, scan, i, e)
                              for i, e in enumerate(st.events))
        else:
            # How many monster waves action `_act` starts: the wave count of its refresh config, or 0 without one.
            def _monster_wave(_act):
                _rc = _act.get("RefreshCfg")
                return int(_rc.get("MonsterWave") or 0) if isinstance(_rc, dict) else 0
            _exp_waves = 0
            for _mi in scan.fired:
                if not (isinstance(_mi, int) and 0 <= _mi < len(scan.room_events)):
                    continue
                for _ma in room_walk.actions(scan.room_events[_mi]):
                    if _ma.get("Type") == 8:
                        _exp_waves += _monster_wave(_ma)
            scan.waves_dead = _exp_waves > 0 and _wk_max >= _exp_waves

    # Collects what the rows of the whole node show: timelines played, NPCs saved, a door opened and chests placed.
    def _chain_node_rows(self, st, scan) -> None:
        scan.opened_boxes = (set(state_store.get_opened_box_ids(self._fight.account_id))
                            if st.scope == "ch2" and self._fight.account_id else set())
        for i, e in enumerate(st.events):
            if not (self._replay_in_slice(st, i, e) and e.get("n") == st.run_current_node):
                continue
            _k = e.get("k")
            if _k == "reversible_timeline":
                _pp = (e.get("p") or {}).get("path")
                if _pp:
                    scan.node_timelines.add(room_walk.timeline_key(_pp))
            elif _k == "appoint_tp":
                scan.node_has_door = True
            elif _k == "server_save_npc":
                _nn = (e.get("p") or {}).get("name")
                if _nn:
                    scan.node_saved_npcs.add(_nn)
            elif _k == "chest_placed":
                _cid = (e.get("p") or {}).get("id")
                if _cid is not None:
                    scan.node_chests.add(_cid)

    # Judges each fired chain: whether it ran to its end, and from which row its rows are dropped to run it again.
    def _chain_judge(self, st, scan) -> None:
        for _i, _e in scan.fired_rows:
            link = ChainLink()
            link.payload = _e.get("p") or {}
            link.event_index, link.action_index = link.payload.get("ev"), link.payload.get("ca")
            try:
                link.config = scan.room_events[link.event_index]
            except (IndexError, TypeError):
                continue
            if link.config.get("Type") not in room_chains.PLAYER_EVENTS:
                continue
            link.members, link.terminals = room_chains.event_chain(room_index.SCENE_EVENTS.get(scan.logic_id or ""), link.event_index)
            self._chain_sealed(scan, link)
            self._chain_opened_chest(st, scan, link)
            self._chain_chests_placed(st, scan, link)
            self._chain_actions_replayed(scan, link)
            self._chain_drop_position(st, link, _i)
            scan.chains.append((_i, link.drop_at, link.sealed))

    # Starts from whether the chain's last events all fired, and not when it starts monsters that are not all dead.
    def _chain_sealed(self, scan, link) -> None:
        link.sealed = link.terminals <= scan.fired
        if link.sealed:
            _has_monster = any(
                any(_a.get("Type") == 8 for _a in room_walk.actions(scan.room_events[_m]))
                for _m in link.members if 0 <= _m < len(scan.room_events))
            if _has_monster and not scan.waves_dead:
                link.sealed = False

    # Counts a chain that adds a chest the account already opened as run to its end.
    def _chain_opened_chest(self, st, scan, link) -> None:
        link.has_opened_chest = st.scope == "ch2" and any(
            _a.get("Type") == room_kinds.Action.ADD_TREASURE_CHEST
            and _a.get("TreasureChestId") is not None
            and int(_a["TreasureChestId"]) in scan.opened_boxes
            for _m in link.members if 0 <= _m < len(scan.room_events)
            for _a in room_walk.actions(scan.room_events[_m]))
        if link.has_opened_chest:
            link.sealed = True

    # Does not count an NPC interaction chain as run to its end when its chests were not all placed in the node.
    def _chain_chests_placed(self, st: ReplayState, scan: ChainScan, link: ChainLink) -> None:
        if (not link.has_opened_chest and link.sealed and st.scope in ("ch1", "ch2")
                and link.config.get("Type") == room_kinds.Event.FINISH_INTERACT_NPC):
            _chest_ids_in_chain = {
                int(_a["TreasureChestId"])
                for _m in link.members if 0 <= _m < len(scan.room_events)
                for _a in room_walk.actions(scan.room_events[_m])
                if (_a.get("Type") == room_kinds.Action.ADD_TREASURE_CHEST
                    and _a.get("TreasureChestId") is not None)
            }
            if not (_chest_ids_in_chain and _chest_ids_in_chain <= scan.node_chests):
                link.sealed = False

    # Does not count a chain as run to its end when an action it ends with has no row in the node.
    def _chain_actions_replayed(self, scan: ChainScan, link: ChainLink) -> None:
        if not link.has_opened_chest and link.sealed and link.terminals == {link.event_index}:
            if link.action_index is None or link.action_index < 0:
                _ca_x = link.config
            else:
                _all = link.config.get("ConditionActions") or []
                _ca_x = _all[link.action_index] if link.action_index < len(_all) else None
            for _act in (room_walk.actions(_ca_x) if _ca_x else ()):
                _at = _act.get("Type")
                if (_at == room_kinds.Action.PLAY_REVERSIBLE_TIMELINE
                        and _act.get("Path")
                        and room_walk.timeline_key(_act["Path"]) not in scan.node_timelines):
                    link.sealed = False
                elif (_at == room_kinds.Action.OPEN_APPOINT_TP_DIR
                        and not scan.node_has_door):
                    link.sealed = False
                elif (_at == room_kinds.Action.SET_CD_NPC_INOFFENSIVE
                        and _act.get("NpcName")
                        and _act["NpcName"] not in scan.node_saved_npcs):
                    link.sealed = False
                elif (_at == room_kinds.Action.ADD_TREASURE_CHEST
                        and _act.get("TreasureChestId") is not None
                        and int(_act["TreasureChestId"]) not in scan.node_chests):
                    link.sealed = False
                if not link.sealed:
                    break

    # Finds the row to drop from: the row of the NPC talked to or hit when the chain starts with that.
    def _chain_drop_position(self, st, link, _i) -> None:
        link.drop_at = _i
        _ttype = link.config.get("Type")
        if _ttype == room_kinds.Event.FINISH_INTERACT_NPC:
            _nid = None
            try:
                _nid = (link.config.get("ConditionActions") or [])[link.action_index].get("NPCId")
            except (IndexError, TypeError):
                pass
            for _j in range(_i - 1, -1, -1):
                _je = st.events[_j]
                if (_je.get("k") == "npc_interact"
                        and (_je.get("f"), _je.get("r")) == st.resumed_rk
                        and (_je.get("p") or {}).get("npc_id") == _nid):
                    link.drop_at = _j
                    break
        elif _ttype == room_kinds.Event.ON_HIT_NPC:
            _hnm = None
            try:
                _hnm = (link.config.get("ConditionActions") or [])[link.action_index].get("NPCName")
            except (IndexError, TypeError):
                pass
            for _j in range(_i - 1, -1, -1):
                _je = st.events[_j]
                if _je.get("k") == "enter_room":
                    break
                if (_je.get("k") == "server_save_npc"
                        and (_je.get("f"), _je.get("r")) == st.resumed_rk
                        and (_je.get("p") or {}).get("name") == _hnm
                        and ((_je.get("p") or {}).get("data") or {}).get("can_hit")):
                    link.drop_at = _j
                    break

    # Drops the room's rows from the first interrupted chain on, when one ran later than every finished chain.
    def _chain_drop_interrupted(self, st: ReplayState, scan: ChainScan) -> None:
        if scan.chains:
            _latest_sealed = max((ci for ci, _, os in scan.chains if os),
                                 default=None)
            _interrupted = [(ci, da) for ci, da, os in scan.chains
                            if not os and (_latest_sealed is None
                                           or ci > _latest_sealed)]
            if _interrupted:
                st.chain_drop_rk = st.resumed_rk
                st.chain_drop_from_idx = min(da for _, da in _interrupted)
                self._fight.log(
                    f"[fs] run-audit slice-replay: scoped rollback -- "
                    f"{len(_interrupted)} interrupted trigger chain(s) in "
                    f"{st.resumed_rk}; dropping this room's rows from idx "
                    f"{st.chain_drop_from_idx} (interact + morph timelines / "
                    f"scene-objs / custom vars) so the client re-runs the "
                    f"chain fresh. Sealed chains + earlier history kept.")

    # Collects the chapter 2 rooms that finish early and did finish.
    def _replay_premature_finished(self, st) -> None:
        st.prem_hazard_finished_rk = set()
        for _pe in st.events:
            if _pe.get("k") != "node_finished":
                continue
            _pf, _pr = _pe.get("f"), _pe.get("r")
            if _pf is None or _pr is None:
                continue
            _plid = story_ch2.STORY.map_connect.get(_pf, {}).get(_pr, {}).get("logic_num")
            if _plid in story_ch2.PREMATURE_FINISH_ROOMS:
                st.prem_hazard_finished_rk.add((_pf, _pr))

    # Whether variable `name` of room (`f`, `r`) is one that the room's finish counts, which a resume keeps.
    def _replay_is_durable_custom_var(self, st: ReplayState, f: int, r: int, name: str) -> bool:
        if not name or f is None or r is None:
            return False
        rk2 = (f, r)
        if rk2 not in st.slid_cache:
            st.slid_cache[rk2] = self._fight.scene_state._current_scene_logic_id(f, r)
        _slid2 = st.slid_cache[rk2]
        return bool(_slid2) and name in (room_index.FINISH_VARIABLES.get(_slid2) or ())

    # Goes through the events of the slice and gathers the state they leave: rooms, variables, NPCs, objects and more.
    def _replay_walk_events(self, st) -> None:
        for idx, evt in enumerate(st.events):
            if not self._replay_in_slice(st, idx, evt):
                continue
            st.n_total += 1
            self._replay_read_row(st, idx, evt)

    # Takes one row of the slice into the state: dropped rows are skipped, the others go to the method of their kind.
    def _replay_read_row(self, st, idx, evt) -> None:
        kind = evt.get("k")
        f, r = evt.get("f"), evt.get("r")
        p = evt.get("p") or {}
        rk = (f, r)
        if self._replay_drops_row(st, idx, kind, f, r, p, rk):
            return
        if kind == "enter_room":
            self._replay_row_enter_room(st, f, r, rk)
        elif kind == "room_cleared":
            self._replay_row_room_cleared(st, f, r, rk)
        elif kind == "scene_var":
            self._replay_row_scene_var(st, f, r, p, rk)
        elif kind == "npc_spawn":
            self._replay_row_npc_spawn(st, f, r, p, rk)
        elif kind == "npc_interact":
            self._replay_row_npc_interact(st, evt, f, r, p)
        elif kind == "scene_obj":
            self._replay_row_scene_obj(st, f, r, p, rk)
        elif kind == "area_removed":
            self._replay_row_area_removed(st, idx, evt, f, r, p, rk)
        elif kind == "story_record":
            self._replay_row_story_record(st, p)
        elif kind == "obstacle":
            self._replay_row_obstacle(st, f, r, p, rk)
        elif kind == "plat":
            self._replay_row_plat(st, f, r, p, rk)
        elif kind == "effect_status":
            self._replay_row_effect_status(st, f, r, p, rk)
        elif kind == "task":
            self._replay_row_task(st, p)
        elif kind == "wave_kill":
            self._replay_row_wave_kill(st, f, r, p, rk)
        elif kind == "maze_progress":
            self._replay_row_maze_progress(st, f, r, p, rk)
        elif kind == "server_save_npc":
            self._replay_row_server_save_npc(st, f, r, p, rk)
        elif kind == "reversible_timeline":
            self._replay_row_reversible_timeline(st, f, r, p, rk)
        elif kind == "appoint_tp":
            self._replay_row_appoint_tp(st, f, r, p, rk)
        elif kind == "func_module":
            self._replay_row_func_module(st, f, r, rk)
        elif kind == "event":
            self._replay_row_event(st, f, r, p, rk)

    # Whether the row at position `idx` is dropped by the rollback of an interrupted chain or by the reverted entry.
    # `kind` is its kind, `f`, `r` and `rk` its room and `p` its payload.
    def _replay_drops_row(self, st, idx, kind, f, r, p, rk) -> bool:
        if (st.chain_drop_rk is not None and rk == st.chain_drop_rk
                and st.chain_drop_from_idx is not None
                and idx >= st.chain_drop_from_idx):
            if kind in _CHAIN_ROLLBACK_DROP_KINDS:
                return True
            if kind == "task":
                if st.chain_task_from is None:
                    st.chain_task_from = p.get("from")
                return True
            if (kind == "scene_var"
                    and p.get("kind") not in ("forever", "tower")
                    and p.get("name") != "first_enter"
                    and not self._replay_is_durable_custom_var(st, f, r, p.get("name"))):
                return True
        if (st.revert_rk and rk == st.revert_rk and st.revert_entry_idx is not None
                and idx >= st.revert_entry_idx):
            if kind in ("npc_spawn", "npc_interact", "scene_obj", "area_removed",
                        "obstacle", "plat", "effect_status", "wave_kill",
                        "server_save_npc", "reversible_timeline", "appoint_tp",
                        "func_module", "event", "chest_placed"):
                return True
            if (kind == "scene_var" and p.get("kind") not in ("forever", "tower")
                    and p.get("name") != "first_enter"
                    and not self._replay_is_durable_custom_var(st, f, r, p.get("name"))):
                return True
        if (st.revert_room_id is not None and kind == "story_record"
                and p.get("room_id") == st.revert_room_id
                and st.revert_entry_idx is not None and idx >= st.revert_entry_idx):
            return True
        return False

    # A room was entered: it becomes the last room entered.
    def _replay_row_enter_room(self, st, f, r, rk) -> None:
        if f is not None and r is not None:
            st.last_pos = rk

    # A room was cleared: it stays cleared, unless it finishes early and has not finished yet, or a maze replays it.
    def _replay_row_room_cleared(self, st, f, r, rk) -> None:
        _plid_rk = story_ch2.STORY.map_connect.get(f, {}).get(r, {}).get("logic_num") \
            if (f is not None and r is not None) else None
        if (_plid_rk in story_ch2.PREMATURE_FINISH_ROOMS
                and rk not in st.prem_hazard_finished_rk):
            pass
        elif f is not None and r is not None and rk not in maze_tables.REPLAYED_ROOMS:
            st.r_cleared.add(rk)

    # A variable was set in a room: tower variables, variables that last and plain room variables are kept apart.
    def _replay_row_scene_var(self, st: ReplayState, f: Optional[int], r: Optional[int], p: dict, rk: tuple) -> None:
        name, val, vk = p.get("name"), p.get("value"), p.get("kind")
        if not name:
            return
        if vk == "tower":
            if self._fight._ch3_floor_cumulative:
                return
            st.r_tower[name] = val
        elif vk == "forever":
            if f is not None and r is not None:
                st.r_forever.setdefault(rk, set()).add(name)
        else:
            if f is not None and r is not None:
                st.r_room.setdefault(rk, {})[name] = val

    # A functional NPC spawned in the room, with where and how it stood.
    def _replay_row_npc_spawn(self, st, f, r, p, rk) -> None:
        nid = p.get("npc_id")
        if f is None or r is None or nid is None:
            return
        st.r_npcs.setdefault(rk, {})[int(nid)] = {
            "pos_key": p.get("pos_key"), "rotation": p.get("rotation"),
            "name": p.get("name"), "kind": p.get("kind")}

    # An NPC was talked to; a talk of an earlier node is also noted, as a behavior room rolls the others back.
    def _replay_row_npc_interact(self, st, evt, f, r, p) -> None:
        nid = p.get("npc_id")
        if f is None or r is None or nid is None:
            return
        st.r_interacted.add((f, r, int(nid)))
        _ni_ord = (chapter_nodes.NODE_CHAIN_INDEX.get(evt.get("n")) if st.scope == "ch1"
                   else evt.get("n"))
        if (_ni_ord is not None
                and getattr(self._fight, "_run_start_ci", None) is not None
                and _ni_ord < self._fight._run_start_ci):
            st.behavior_loader_protected_interacts.add((f, r, int(nid)))

    # A scene object was shown or hidden, unless the scene shows it by default.
    def _replay_row_scene_obj(self, st, f, r, p, rk) -> None:
        path = p.get("path")
        if f is None or r is None or not path:
            return
        _sl = self._fight.scene_state._current_scene_logic_id(f, r)
        if _sl and path in room_index.ENTRY_OBJECTS.get(_sl, ()):
            return
        st.r_objs.setdefault(rk, {})[path] = {"visible": bool(p.get("visible"))}

    # An area was removed for good, and noted as removed after the node was entered when it was.
    def _replay_row_area_removed(self, st, idx, evt, f, r, p, rk) -> None:
        key = p.get("key")
        if f is None or r is None or not key:
            return
        _lst = st.r_areas.setdefault(rk, [])
        _ent = {"key": key, "tag": p.get("tag")}
        if _ent not in _lst:
            _lst.append(_ent)
        if idx > st.last_marker_idx and evt.get("n") == st.run_current_node:
            st.post_marker_areas.setdefault(rk, set()).add((key, p.get("tag")))

    # A story was recorded for a room id.
    def _replay_row_story_record(self, st: ReplayState, p: dict) -> None:
        _rid = p.get("room_id")
        if _rid is not None:
            st.r_story[_rid] = p.get("story_id")

    # An obstacle was switched on or off.
    def _replay_row_obstacle(self, st, f, r, p, rk) -> None:
        _ok = p.get("key") or p.get("tag")
        if f is not None and r is not None and _ok:
            st.r_obstacles.setdefault(rk, {})[_ok] = {
                "key": p.get("key"), "tag": p.get("tag"),
                "active": bool(p.get("active"))}

    # A platform moved.
    def _replay_row_plat(self, st, f, r, p, rk) -> None:
        _pn = p.get("name")
        if f is not None and r is not None and _pn:
            st.r_plats.setdefault(rk, {})[_pn] = {
                "name": _pn, "anim": p.get("anim")}

    # An effect was hidden.
    def _replay_row_effect_status(self, st, f, r, p, rk) -> None:
        _en = p.get("effect_name")
        if f is not None and r is not None and _en:
            st.r_effect_hidden.setdefault(rk, set()).add(_en)

    # The battle task moved on.
    def _replay_row_task(self, st: ReplayState, p: dict) -> None:
        _to = p.get("to")
        if _to is not None:
            st.r_task = _to

    # The waves killed so far in the room were counted.
    def _replay_row_wave_kill(self, st, f, r, p, rk) -> None:
        _wc = p.get("count")
        if f is not None and r is not None and _wc is not None:
            st.r_wave_kill[rk] = _wc

    # The progress of a maze room was counted.
    def _replay_row_maze_progress(self, st, f, r, p, rk) -> None:
        _mpc = p.get("cnt")
        if f is not None and r is not None and _mpc is not None:
            st.r_maze_progress[rk] = _mpc

    # The server saved the data of an NPC.
    def _replay_row_server_save_npc(self, st, f, r, p, rk) -> None:
        _svn = p.get("name")
        if f is not None and r is not None and _svn and isinstance(p.get("data"), dict):
            st.r_server_save_npc.setdefault(rk, {})[_svn] = p["data"]

    # A reversible timeline played: kept to play again, or counted as a plain flip in chapter 3.
    def _replay_row_reversible_timeline(self, st, f, r, p, rk) -> None:
        _rtp = p.get("path")
        if self._fight._ch3_floor_cumulative:
            pass
        elif f is not None and r is not None and _rtp:
            if st.scope == "ch3":
                _rn3 = room_walk.timeline_key(_rtp)
                _rsl3 = self._fight.scene_state._current_scene_logic_id(f, r)
                _rcfg3 = (room_index.REVERSIBLE_TIMELINES.get(_rsl3 or "") or {}).get(_rn3) or {}
                if _rcfg3.get("save"):
                    st.r_reversible_tl.setdefault(rk, {})[
                        _rcfg3.get("path") or _rtp] = {
                            "plat": _rcfg3.get("plat") or p.get("plat") or "",
                            "rewind": _rcfg3.get("rewind", p.get("rewind") or 0),
                        }
                elif (_rcfg3.get("rewind", p.get("rewind") or 0)) == 0:
                    st.r_rtl_leaf[_rn3] = st.r_rtl_leaf.get(_rn3, 0) + 1
            else:
                _dst = (st.r_reversible_tl_post if rk in st.fm_seen
                        else st.r_reversible_tl)
                _dst.setdefault(rk, {})[_rtp] = {
                    "plat": p.get("plat") or "",
                    "rewind": p.get("rewind") or 0,
                }

    # A room script opened a door.
    def _replay_row_appoint_tp(self, st, f, r, p, rk) -> None:
        _atd = p.get("dir")
        if f is not None and r is not None and _atd is not None:
            st.r_appoint_tp.setdefault(rk, {})[_atd] = (
                p.get("pos_key") or f"tp{_atd}")

    # A function module ran in the room, so that its later timelines count as after it.
    def _replay_row_func_module(self, st, f, r, rk) -> None:
        if f is not None and r is not None:
            st.fm_seen.add(rk)

    # A room event fired, with the action that fired it.
    def _replay_row_event(self, st, f, r, p, rk) -> None:
        if f is not None and r is not None:
            _ev_idx, _ca_idx = p.get("ev"), p.get("ca")
            if _ev_idx is not None:
                st.r_events.setdefault(rk, []).append((_ev_idx, _ca_idx))

    # Adds what the actions of the fired room events did: reversible timelines and the visibility of scene objects.
    def _replay_event_effects(self, st: ReplayState) -> None:
        for _erk, _pairs in (st.r_events.items()
                             if not self._fight._ch3_floor_cumulative else ()):
            _eslid = self._fight.scene_state._current_scene_logic_id(_erk[0], _erk[1])
            _eevs = room_index.SCENE_EVENTS.get(_eslid or "")
            if not _eevs:
                continue
            _seen_pair = set()
            for (_ei, _ci) in _pairs:
                if (_ei, _ci) in _seen_pair:
                    continue
                _seen_pair.add((_ei, _ci))
                try:
                    _cfg_ev = _eevs[_ei]
                except (IndexError, TypeError):
                    continue
                if _ci is None or _ci < 0:
                    _ev_cas = [_cfg_ev]
                else:
                    _all_cas = _cfg_ev.get("ConditionActions") or []
                    if _ci >= len(_all_cas):
                        continue
                    _ev_cas = [_all_cas[_ci]]
                for _cfg_ca in _ev_cas:
                    for _act in room_walk.actions(_cfg_ca):
                        _at = _act.get("Type")
                        if _at == room_kinds.Action.PLAY_REVERSIBLE_TIMELINE and _act.get("Path"):
                            if st.scope == "ch3" and not _act.get("IsSaveState"):
                                continue
                            st.r_reversible_tl.setdefault(_erk, {}).setdefault(
                                _act["Path"], {"plat": _act.get("Plat") or "",
                                               "rewind": _act.get("Rewind") or 0})
                        elif _at == room_kinds.Action.SET_SCENE_OBJ_VISIBLE and _act.get("ObjName"):
                            _ovn = _act["ObjName"]
                            _osl = self._fight.scene_state._current_scene_logic_id(_erk[0], _erk[1])
                            if _osl and _ovn in room_index.ENTRY_OBJECTS.get(_osl, ()):
                                continue
                            st.r_objs.setdefault(_erk, {})[_ovn] = {
                                "visible": bool(_act.get("Visible"))}

    # Works out which reversible timelines of a chapter 3 room were played an odd number of times.
    def _replay_net_flips(self, st: ReplayState) -> None:
        self._fight._replay_net_flips = []
        if st.scope == "ch3" and not self._fight._ch3_floor_cumulative:
            _nf = self._replay_timeline_plays(st)
            _rsl = self._fight.scene_state._current_scene_logic_id(*st.last_pos) if st.last_pos else None
            _cf = self._room_timeline_plays(_rsl)
            for _pn5, _tot in _nf.items():
                if (_tot - _cf.get(_pn5, 0)) % 2 == 1:
                    _pcfg = self._timeline_config(_rsl, _pn5)
                    self._fight._replay_net_flips.append({
                        "path": _pcfg.get("path") or _pn5,
                        "plat": _pcfg.get("plat") or "",
                        "rewind": 0,
                    })

    # How often each reversible timeline was played in the replayed run, by timeline name.
    # The ones played by an event count once for each event row, and the ones only counted at leaf level are added after.
    def _replay_timeline_plays(self, st: ReplayState) -> dict:
        _nf: dict = {}
        _event_paths = set()
        for _erk2, _pairs2 in st.r_events.items():
            _esl2 = self._fight.scene_state._current_scene_logic_id(_erk2[0], _erk2[1])
            _eevs2 = room_index.SCENE_EVENTS.get(_esl2 or "")
            if not _eevs2:
                continue
            for (_ei2, _ci2) in _pairs2:
                try:
                    _cev2 = _eevs2[_ei2]
                except (IndexError, TypeError):
                    continue
                _cas2 = ([_cev2] if (_ci2 is None or _ci2 < 0)
                         else [(_cev2.get("ConditionActions") or [None])[_ci2]]
                         if _ci2 < len(_cev2.get("ConditionActions") or []) else [])
                for _ca2 in _cas2:
                    if not _ca2:
                        continue
                    for _a2 in room_walk.actions(_ca2):
                        if (_a2.get("Type") == room_kinds.Action.PLAY_REVERSIBLE_TIMELINE
                                and _a2.get("Path")
                                and not _a2.get("IsSaveState")
                                and (_a2.get("Rewind") or 0) == 0):
                            _pn2 = room_walk.timeline_key(_a2["Path"])
                            _nf[_pn2] = _nf.get(_pn2, 0) + 1
                            _event_paths.add(_pn2)
        for _pn3, _lc in st.r_rtl_leaf.items():
            if _pn3 not in _event_paths:
                _nf[_pn3] = _nf.get(_pn3, 0) + _lc
        return _nf

    # How often each reversible timeline is played by the start events of the room's scene `scene_logic`, by timeline name.
    # Those plays happen again on entering the room, so they are not part of the replayed run's own flips.
    def _room_timeline_plays(self, scene_logic: Optional[str]) -> dict:
        _cf: dict = {}
        for _rev in (room_index.SCENE_EVENTS.get(scene_logic or "") or []):
            if _rev.get("Type") not in (0, 1):
                continue
            for _ra in room_walk.actions(_rev):
                if (_ra.get("Type") == room_kinds.Action.PLAY_REVERSIBLE_TIMELINE
                        and _ra.get("Path")
                        and not _ra.get("IsSaveState")
                        and (_ra.get("Rewind") or 0) == 0):
                    _pn4 = room_walk.timeline_key(_ra["Path"])
                    _cf[_pn4] = _cf.get(_pn4, 0) + 1
        return _cf

    # The settings of the reversible timeline `name`: those of scene `scene_logic`, else of any scene that has it, else none.
    def _timeline_config(self, scene_logic: Optional[str], name: str) -> dict:
        _pcfg = (room_index.REVERSIBLE_TIMELINES.get(scene_logic or "") or {}).get(name) or {}
        if not _pcfg:
            for _anysl, _m in room_index.REVERSIBLE_TIMELINES.items():
                if name in _m:
                    _pcfg = _m[name]
                    break
        return _pcfg

    # Adds the rooms of finished nodes that the log has no room cleared row for.
    def _replay_backfill_cleared(self, st: ReplayState) -> None:
        if self._audit_scope() == "ch1" and self._fight.account_id:
            try:
                _finished_nodes_rc = set(state_store.get_finished_node_ids(self._fight.account_id))
                _cleared_keys_rc = state_store.get_cleared_room_keys(self._fight.account_id)
                _rc_backfilled = []
                for _fid_rc, _rooms_rc in fight_rooms.MAP_CONNECT.items():
                    for _rn_rc, _rd_rc in _rooms_rc.items():
                        _rk_rc = (_fid_rc, _rn_rc)
                        if _rk_rc in st.r_cleared:
                            continue
                        if self._fight._run_start_ci is None and _rk_rc not in _cleared_keys_rc:
                            continue
                        _owner_rc = chapter_nodes.LAST_ROOM_ID_TO_NODE.get(_rd_rc.get("logic_num"))
                        if not (_owner_rc and _owner_rc[0] in _finished_nodes_rc):
                            continue
                        if self._fight._run_start_ci is not None:
                            _owner_ci_rc = chapter_nodes.NODE_CHAIN_INDEX.get(_owner_rc[0])
                            if _owner_ci_rc is not None and _owner_ci_rc >= self._fight._run_start_ci:
                                continue
                        st.r_cleared.add(_rk_rc)
                        st.r_room.setdefault(_rk_rc, {}).setdefault("first_enter", True)
                        _rc_backfilled.append((_rk_rc, _owner_rc))
                if _rc_backfilled:
                    self._fight.log(f"[fs] run-audit slice-replay: r_cleared "
                             f"backfilled from persisted cleared_room_keys "
                             f"(audit log had no room_cleared row, but the "
                             f"owning node is genuinely finished) -- prevents "
                             f"a false first_enter strip below: {_rc_backfilled}")
            except Exception as _e:
                self._fight.log(f"[fs] run-audit slice-replay: r_cleared backfill "
                         f"failed: {_e}")

    # Gives the fight the cleared rooms and the NPCs talked to, rolling back those of a room that never cleared.
    def _replay_apply_cleared(self, st: ReplayState) -> None:
        self._fight._cleared_rooms |= st.r_cleared
        if room_index.BEHAVIOR_ROOMS:
            _r_interacted_kept = set()
            for _rif, _rir, _rinid in st.r_interacted:
                _riek = (_rif, _rir, _rinid)
                if _riek in st.behavior_loader_protected_interacts:
                    _r_interacted_kept.add(_riek)
                    continue
                _rird = fight_rooms.MAP_CONNECT.get(_rif, {}).get(_rir)
                _riln = _rird.get("logic_num") if _rird else None
                if (_riln in room_index.BEHAVIOR_ROOMS
                        and (_rif, _rir) not in self._fight._cleared_rooms):
                    self._fight.log(f"[fs] run-audit slice-replay: behavior_loader "
                             f"room ({_rif}, {_rir}) interact of npc "
                             f"{_rinid} rolled back -- room itself never "
                             f"durably cleared this run (no raw chain data "
                             f"to check per-interact completeness)")
                    continue
                _r_interacted_kept.add(_riek)
            st.r_interacted = _r_interacted_kept
        self._fight._interacted_npc_ids |= st.r_interacted

    # Gives the fight the tower, room, forever, NPC and scene object variables, dropping the first-enter ones of uncleared rooms.
    def _replay_apply_variables(self, st: ReplayState) -> None:
        for k, v in st.r_tower.items():
            self._fight.tower_sync_vars[k] = v
        for rk, vars_ in st.r_room.items():
            _fe_has_combat = True
            if self._audit_scope() in ("ch1", "ch2"):
                _fe_slid = self._fight.scene_state._current_scene_logic_id(rk[0], rk[1])
                _fe_evs = room_index.SCENE_EVENTS.get(_fe_slid or "") or []
                _fe_has_combat = any(
                    _fe_a.get("Type") == 8
                    for _fe_e in _fe_evs for _fe_a in room_walk.actions(_fe_e))
            if (rk not in st.r_cleared and "first_enter" in vars_ and _fe_has_combat
                    and not (self._fight._ch3_floor_cumulative
                             and st.ch3_fc_first_owner is not None
                             and rk == st.ch3_fc_first_rk)):
                if self._fight.scene_state._current_scene_logic_id(rk[0], rk[1]) == "Sc0203.102303":
                    vars_ = {k: v for k, v in vars_.items()
                             if self._replay_is_durable_custom_var(st, rk[0], rk[1], k)}
                else:
                    vars_ = {}
                st.r_server_save_npc.pop(rk, None)
                _pm = st.post_marker_areas.get(rk)
                if _pm and rk in st.r_areas:
                    st.r_areas[rk] = [a for a in st.r_areas[rk]
                                   if (a["key"], a.get("tag")) not in _pm]
                    if not st.r_areas[rk]:
                        st.r_areas.pop(rk, None)
                if not vars_:
                    continue
            self._fight.room_sync_vars.setdefault(rk, {}).update(vars_)
        for rk, names in st.r_forever.items():
            self._fight._forever_vars.setdefault(rk, set()).update(names)
        for rk, npcs in st.r_npcs.items():
            self._fight._room_func_npcs.setdefault(rk, {}).update(npcs)
        for rk, objs in st.r_objs.items():
            self._fight._scene_obj_visible.setdefault(rk, {}).update(objs)

    # Queues the static story of the room the player is in when the run continues and the room is not cleared.
    def _replay_room_story(self, st: ReplayState) -> None:
        if (self._audit_scope() == "ch1" and self._fight._run_is_genuine_continue
                and self._fight.current_floor_id is not None
                and self._fight.current_room_num is not None):
            try:
                _trsi_ln = (fight_rooms.MAP_CONNECT.get(self._fight.current_floor_id, {})
                            .get(self._fight.current_room_num, {}).get("logic_num"))
                _trsi_sid = fight_rooms.ROOM_STORIES.get(_trsi_ln) if _trsi_ln is not None else None
                _trsi_pending_settle = (
                    state_store.get_pending_settle(self._fight.account_id, "ch1")
                    if self._fight.account_id else None)
                _trsi_gate_unmet = self._fight.transitions._room_tp_gate_unmet(
                    self._fight.current_floor_id, self._fight.current_room_num)
                if _trsi_sid and _trsi_pending_settle:
                    self._fight.log(f"[fs] run-audit slice-replay: room "
                             f"(floor={self._fight.current_floor_id}, room_num="
                             f"{self._fight.current_room_num}, logic_num={_trsi_ln}) "
                             f"has a static tower_room StoryId ({_trsi_sid}) "
                             f"but a settle push is ALSO pending for this "
                             f"scope -- dismissing it routes through the "
                             f"chapter map, whose own Start-button click "
                             f"already replays this story natively; NOT "
                             f"queuing our own push (would double/triple-fire "
                             f"it, device-confirmed 2026-09-18)")
                elif (_trsi_sid and (
                        (self._fight.current_floor_id, self._fight.current_room_num)
                        not in self._fight._cleared_rooms
                        or _trsi_gate_unmet)):
                    self._fight._resume_entry_story_id = _trsi_sid
                    self._fight.log(f"[fs] run-audit slice-replay: room "
                             f"(floor={self._fight.current_floor_id}, room_num="
                             f"{self._fight.current_room_num}, logic_num={_trsi_ln}) "
                             f"has a static tower_room StoryId ({_trsi_sid}) "
                             f"and is still uncleared or has an unmet TP-gate "
                             f"var ({_trsi_gate_unmet}) -- queuing a replay "
                             f"push (genuine Continue skips this client-side)")
            except Exception as _e:
                self._fight.log(f"[fs] TOWER_ROOM_STORY_IDS replay check failed: {_e}")

    # Marks the first room of a node as entered when its predecessor's settle story already ran.
    def _replay_settle_first_enter(self, st: ReplayState) -> None:
        if (self._fight._ch3_floor_cumulative and st.run_current_node is not None
                and self._fight.account_id):
            _pred = next((p for p, nx in story_ch3.STORY.next_main.items()
                          if nx == st.run_current_node), None)
            _cur_sm = (story_ch3.STORY.node_floors.get(st.run_current_node) or {}).get("scene_map")
            _pred_sm = (story_ch3.STORY.node_floors.get(_pred) or {}).get("scene_map")
            _fr_num = (story_ch3.STORY.node_floors.get(st.run_current_node) or {}).get("first_room_num")
            _fr_slid = (self._fight.scene_state._current_scene_logic_id(_cur_sm, _fr_num)
                        if (_cur_sm is not None and _fr_num is not None) else None)
            _has_settle_onenter = any(
                _a.get("Type") == room_kinds.Action.PLAY_STORY and _a.get("IsSettleStory")
                for _ev in (room_index.SCENE_EVENTS.get(_fr_slid or "") or [])
                if _ev.get("Type") == room_kinds.Event.ON_FIRST_ENTER
                for _a in room_walk.actions(_ev))
            if (_pred is not None and _pred_sm == _cur_sm and _has_settle_onenter
                    and _pred in state_store.get_finished_node_ids(self._fight.account_id)):
                _frk = (_cur_sm, _fr_num)
                self._fight.room_sync_vars.setdefault(_frk, {})["first_enter"] = True
                self._fight.log(f"[fs] run-audit slice-replay: predecessor node "
                         f"{_pred} finished + first room {_frk} ON_FIRST_ENTER "
                         f"has an IsSettleStory PLAY_STORY -- pre-seeding "
                         f"first_enter for node {st.run_current_node} so that "
                         f"settle cutscene is skipped")
            self._fight.node_exits._set_ch3_backward_tp_block(st.run_current_node)

    # Removes the settle areas of the shared first room, as the predecessor's story did.
    def _replay_first_room_areas(self, st: ReplayState) -> None:
        if (self._fight._ch3_floor_cumulative and st.ch3_fc_first_rk is not None
                and st.ch3_fc_first_owner is not None):
            _fr_slid = self._fight.scene_state._current_scene_logic_id(*st.ch3_fc_first_rk)
            _settle_keys = room_index.SETTLE_AREAS.get(_fr_slid or "") or ()
            if _settle_keys:
                _lst = st.r_areas.setdefault(st.ch3_fc_first_rk, [])
                _have = {(_a.get("key"), _a.get("tag")) for _a in _lst}
                for _sk in sorted(_settle_keys):
                    if (_sk, None) not in _have:
                        _lst.append({"key": _sk, "tag": None})
                self._fight.log(f"[fs] run-audit slice-replay: ch3 shared first room "
                         f"{st.ch3_fc_first_rk} -- ensuring predecessor settle-VN "
                         f"area(s) {sorted(_settle_keys)} are removed "
                         f"({_fr_slid})")

    # Gives back the ambush of a room whose area was removed while its gate variable is still unmet.
    def _replay_ambush_areas(self, st: ReplayState) -> None:
        for _mrk, _mlst in list(st.r_areas.items()):
            _m_slid = self._fight.scene_state._current_scene_logic_id(_mrk[0], _mrk[1])
            _m_keys = room_index.ONCE_MONSTER_AREAS.get(_m_slid or "") or ()
            if not _m_keys:
                continue
            _m_have = {a.get("key") for a in _mlst}
            if not (_m_have & _m_keys):
                continue
            _m_unmet = self._fight.transitions._room_tp_gate_unmet(_mrk[0], _mrk[1])
            if not _m_unmet:
                continue
            _mfiltered = [a for a in _mlst if a.get("key") not in _m_keys]
            if len(_mfiltered) != len(_mlst):
                st.r_areas[_mrk] = _mfiltered
                self._fight.log(f"[fs] run-audit slice-replay: room {_mrk} "
                         f"({_m_slid}) has an ambush AREA removal "
                         f"({_m_have & _m_keys}) but its own TP-gate var(s) "
                         f"{_m_unmet} are still unmet -- dropping the "
                         f"replayed forever-removal so the player can walk "
                         f"into it again and respawn the encounter")

    # Gives the fight what was found for the scene to replay: areas, records, obstacles, platforms and timelines.
    def _replay_publish(self, st: ReplayState) -> None:
        self._fight._replay_removed_areas = st.r_areas
        self._fight._replay_story_records = st.r_story
        self._fight._replay_obstacles = st.r_obstacles
        self._fight._replay_plats = st.r_plats
        self._fight._replay_effect_hidden = st.r_effect_hidden
        self._fight._replay_server_save_npc = st.r_server_save_npc
        self._fight._replay_reversible_tl = st.r_reversible_tl
        self._fight._replay_reversible_tl_post = st.r_reversible_tl_post
        for _atp_rk, _atp_dirs in st.r_appoint_tp.items():
            self._fight._appoint_tp_dirs_opened.setdefault(_atp_rk, {}).update(_atp_dirs)

    # Sets the battle task the run was on.
    def _replay_task(self, st: ReplayState) -> None:
        if st.chain_task_from is not None:
            self._fight.current_task_id = st.chain_task_from
        elif st.r_task is not None:
            self._fight.current_task_id = st.r_task

    # Puts a multi-node floor's player in its first room and clears what replays.
    def _replay_first_room_position(self, st: ReplayState) -> None:
        if self._fight._ch3_floor_cumulative and st.run_current_node is not None:
            _nsr = story_ch3.STORY.node_floors.get(st.run_current_node) or {}
            _nsr_map = _nsr.get("scene_map")
            _nsr_rn = _nsr.get("first_room_num")
            if _nsr_map is not None and _nsr_rn is not None:
                st.last_pos = (_nsr_map, _nsr_rn)
            self._fight._replay_net_flips = []
            self._fight._replay_reversible_tl = {}
            self._fight._replay_reversible_tl_post = {}

    # Gives the fight the wave kills and the maze progress of the room the player is in.
    def _replay_wave_and_maze(self, st: ReplayState) -> None:
        self._fight._last_audited_room = st.last_pos or self._fight._last_audited_room
        st.rwk = st.r_wave_kill.get(st.last_pos) if st.last_pos is not None else None
        if st.rwk is not None:
            self._fight.wave_kill_count = st.rwk
        self._fight._replay_wave_kills = dict(st.r_wave_kill)

        _rmp = st.r_maze_progress.get(st.last_pos) if st.last_pos is not None else None
        if _rmp is not None:
            self._fight._maze_evacuate_cnt = _rmp

    # Queues the post-wave modules of the room when their chain was left unfinished.
    def _replay_post_wave(self, st: ReplayState) -> None:
        self._fight._replay_rerun_func_modules = []
        if (st.scope == "ch3" and st.last_pos is not None
                and not self._fight._ch3_floor_cumulative):
            _pw_slid = self._fight.scene_state._current_scene_logic_id(st.last_pos[0], st.last_pos[1])
            _pw_mods = room_index.POST_WAVE_MODULES.get(_pw_slid or "") or []
            if _pw_mods:
                # Whether row `e` at position `i` is in the slice, in the last room entered, under the node the run started in.
                def _pw_node_row(i, e):
                    return (self._replay_in_slice(st, i, e)
                            and (e.get("f"), e.get("r")) == st.last_pos
                            and e.get("n") == st.run_start_node)
                _pw_cleared = any(e.get("k") == "room_cleared" and _pw_node_row(i, e)
                                  for i, e in enumerate(st.events))
                _pw_wk = max((int((e.get("p") or {}).get("count") or 0)
                             for i, e in enumerate(st.events)
                             if e.get("k") == "wave_kill" and _pw_node_row(i, e)),
                             default=0)
                _pw_appoint = any(e.get("k") == "appoint_tp" and _pw_node_row(i, e)
                                  for i, e in enumerate(st.events))
                _pw_rid = ((fight_rooms.MAP_CONNECT.get(st.last_pos[0], {}) or {})
                           .get(st.last_pos[1]) or {}).get("logic_num")
                _pw_exp = ((fight_rooms.ROOM_EVENTS.get(_pw_rid) or {})
                           .get("per_node_expected_wave_kills") or {}).get(str(st.run_start_node))
                if (not _pw_cleared and isinstance(_pw_exp, int)
                        and _pw_wk >= _pw_exp and not _pw_appoint):
                    self._fight._replay_rerun_func_modules = list(_pw_mods)
                    self._fight.log(f"[fs] run-audit slice-replay: post-wave chain "
                             f"{_pw_mods} INCOMPLETE for {st.last_pos} (wave "
                             f"{_pw_wk}/{_pw_exp} dead, exit TP never opened) -- "
                             f"will re-push run_func_module on scene_ready")

    # Logs what the replay found.
    def _replay_log_summary(self, st) -> None:
        self._fight.log(f"[fs] run-audit slice-replay (scope={st.scope}, "
                 f"run_start_node={st.run_start_node}, start_ci={st.start_ci}, "
                 f"marker@{st.last_marker_idx}): "
                 f"{st.n_total}/{len(st.events)} event(s) in slice -> "
                 f"{len(st.r_cleared)} cleared, {len(st.r_tower)} tower-var, "
                 f"{sum(len(v) for v in st.r_room.values())} room-var, "
                 f"{sum(len(v) for v in st.r_npcs.values())} npc, "
                 f"{len(st.r_interacted)} interacted, "
                 f"{sum(len(v) for v in st.r_objs.values())} scene-obj; "
                 f"task={st.r_task}; wave_kill={st.rwk}; last room {st.last_pos}")
