# How the nodes of chapters 1 to 3 end in a fight: which node a room is in, what a settling crossing saves and shows.

from typing import Optional
import time

from features.story_data import chapter1 as story_ch1, chapter2 as story_ch2, chapter3 as story_ch3
from features.fight_rooms import data as fight_rooms
from features.chapter_nodes import data as chapter_nodes
from features.room_scripts import data as script_settings
from features.room_scripts import index as room_index
import state_store
from core import seri

from features.chapter_nodes.fight_exits_ch2 import Chapter2Exits
from features.chapter_nodes.fight_exits_ch3 import Chapter3Exits


# The node exits of one fight connection.
class NodeExits(Chapter2Exits, Chapter3Exits):
    # `fight` is the fight session whose node exits these are.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to

    # The chapter 1 node a room belongs to: the last node of the floor, in order, whose room range holds `room_logic_num`.
    # The later node wins in a room two nodes share, because the player is moving on into it.
    @staticmethod
    def _resolve_node_for_room_logic_num(floor_id: int, room_logic_num: int) -> Optional[int]:
        candidates = [
            (info["first_room_id"], info["last_room_id"], node_id)
            for node_id, info in story_ch1.NODE_TO_FLOOR.items()
            if info["floor_id"] == floor_id
        ]
        candidates.sort()
        resolved = None
        for first_room_id, last_room_id, node_id in candidates:
            if first_room_id <= room_logic_num <= last_room_id:
                resolved = node_id
        return resolved

    # Whether the room the player is in ends a different node than the one being played (chapter 1 or 2).
    # It only counts on a fresh node entry or a genuine continue, in a scene that has settle areas.
    def _is_shared_boundary_settle_retry(self) -> bool:
        try:
            if not (self._fight._fresh_node_entry or self._fight._run_is_genuine_continue):
                return False
            if not room_index.SETTLE_AREAS.get(self._fight.scene_state._current_scene_logic_id()):
                return False
            _scope = self._fight.run_audit._audit_scope()
            if _scope == "ch2":
                _owner_tbl, _cur_node = chapter_nodes.CHAPTER2.last_room_to_node, self._fight._ch2_node_id
            elif _scope == "ch1":
                _owner_tbl, _cur_node = chapter_nodes.LAST_ROOM_ID_TO_NODE, self._fight._ch1_node_id
            else:
                return False
            _own = _owner_tbl.get(self._room_logic_num() or -1)
            return bool(_own and _own[0] != _cur_node)
        except Exception:
            return False

    # The game's logic number of room `room_num` on floor `floor_id`, the current ones by default, or None when it is unknown.
    def _room_logic_num(self, floor_id=None, room_num=None):
        try:
            if floor_id is None:
                floor_id = self._fight.current_floor_id
            if room_num is None:
                room_num = self._fight.current_room_num
            rd = fight_rooms.MAP_CONNECT.get(floor_id, {}).get(room_num)
            return rd["logic_num"] if rd else None
        except Exception:
            return None

    # The scene variables a continued run needs set again in this scene, or None when the run is not a genuine continue.
    # They are only given while the entry is recent, because later the game has set them itself.
    def _node_continue_recovery_vars(self) -> Optional[dict]:
        if not self._fight._run_is_genuine_continue:
            return None
        if self._fight._fresh_entry_ts and (time.time() - self._fight._fresh_entry_ts
                                     > script_settings.CONTINUE_RECOVERY_SECONDS):
            return None
        return room_index.CONTINUE_RECOVERY.get(self._fight.scene_state._current_scene_logic_id())

    # Where a continued run starts in this scene, or None when the run is not a genuine continue.
    # Chapter 3's floor-cumulative runs keep the game's start, and each scene is moved once.
    def _node_continue_born_pos_override(self):
        if not self._fight._run_is_genuine_continue:
            return None
        if self._fight._ch3_floor_cumulative:
            return None
        slid = self._fight.scene_state._current_scene_logic_id()
        if not slid or slid in self._fight._born_pos_override_applied_slids:
            return None
        return script_settings.CONTINUE_START_POSITIONS.get(slid)

    # The node that crossing door `tp_dir` of room `room_num` settles, or None.
    # The floor is the one the client hinted for that crossing, else the one at place `floor_ord` of the chapter's floor order.
    def _resolve_tp_settle_node(self, floor_ord, room_num, tp_dir):
        hint = self._fight._tp_settle_hint
        smap = None
        if (hint and hint.get("room_num") == room_num
                and hint.get("tp_dir") == tp_dir):
            smap = hint.get("floor_id")
        if smap is None:
            order = (story_ch3.STORY.floor_order if self._fight._ch3_node_id
                     else story_ch2.STORY.floor_order if self._fight._ch2_node_id
                     else story_ch1.FLOOR_ORDER)
            if isinstance(floor_ord, int) and 1 <= floor_ord <= len(order):
                smap = order[floor_ord - 1]
        if smap is None:
            return None
        return chapter_nodes.NODE_SETTLE_ON_TP.get((smap, room_num, tp_dir))

    # Settles the node that a room transition is about to end, before the transition is answered.
    # A side story machine does its own. Failing here never stops the transition, and the hint is always dropped.
    def handle_tp_next_room_before(self, floor_ord: int, room_num: int, tp_dir: int) -> None:
        try:
            _scm = self._fight.stage_machine._ss_machine()
            if _scm is not None and hasattr(_scm, "on_tp_before"):
                _scm.on_tp_before(floor_ord, room_num, tp_dir)
                return
            hit = self._resolve_tp_settle_node(floor_ord, room_num, tp_dir)
            if hit is None:
                self._fight.log(f"[fs] 221 tp_next_room_before (floor_ord={floor_ord}, "
                         f"room_num={room_num}, tp_dir={tp_dir}) -- no NODE_SETTLE_"
                         f"ON_TP entry, nothing to settle")
                return
            if not self._fight.account_id:
                return
            self._fight.log(f"[fs] 221 tp_next_room_before -> {hit['chapter']} node "
                     f"{hit['node_id']} ({hit['tag']}) -- settling")
            if hit["chapter"] == "ch2":
                self._handle_ch2_node_exit(hit)
            elif hit["chapter"] == "ch3":
                self._handle_ch3_node_exit(hit)
            else:
                self._handle_node_exit_bookkeeping({**hit, "via": "proto221"})
        except Exception as e:
            self._fight.log(f"[fs] 221 tp_next_room_before bookkeeping failed "
                     f"(transition unaffected): {e}")
        finally:
            self._fight._tp_settle_hint = None

    # Handles the exit of a chapter 1 node: saves it and pushes its settle screen, once per session.
    # A node finished before this run began is only walked through, and an active story defers the screen until it ends.
    def _handle_node_exit_bookkeeping(self, node_exit: dict) -> None:
        _exit_node = node_exit["node_id"]
        _fin = (state_store.get_finished_node_ids(self._fight.account_id)
                if self._fight.account_id else [])
        _exit_ord = (chapter_nodes.NODE_CHAIN_INDEX.get(_exit_node, 10 ** 9)
                     if not self._fight._ch2_node_id else _exit_node)
        if (_exit_node in _fin
                and getattr(self._fight, "_run_start_ci", None) is not None
                and _exit_ord < self._fight._run_start_ci):
            self._fight.log(f"[fs] {node_exit.get('via', 'judge_tp')} triggered node-exit for "
                     f"node {_exit_node} ({node_exit['tag']}) but it's a "
                     f"finished node strictly before this run's start "
                     f"(order {_exit_ord} < {self._fight._run_start_ci}) -- "
                     f"backtracking through, NOT pushing gs2c_chapter_node_"
                     f"save (would pop the settle screen over live gameplay)")
            return
        if node_exit["node_id"] in self._fight._node_save_pushed_this_session:
            self._fight.log(f"[fs] {node_exit.get('via', 'judge_tp')} triggered node-exit for "
                     f"node {node_exit['node_id']} ({node_exit['tag']}) but "
                     f"gs2c_chapter_node_save was already pushed for it THIS "
                     f"SESSION -- NOT re-triggering the settle screen a second "
                     f"time (within-session revisit)")
            return
        self._fight._node_save_pushed_this_session.add(node_exit["node_id"])
        self._do_node_exit_data_bookkeeping(node_exit)
        if self._fight._story_active:
            self._fight._pending_node_exit = node_exit
            self._fight._pending_node_exit_defer_started = time.time()
            if self._fight.account_id:
                state_store.set_pending_settle(
                    self._fight.account_id, "ch1", node_exit["node_id"], node_exit["tag"])
            self._fight.log(f"[fs] {node_exit.get('via', 'judge_tp')} triggered node-exit for "
                     f"node {node_exit['node_id']} ({node_exit['tag']}) but "
                     f"a story is currently active -- deferring the VISUAL "
                     f"gs2c_chapter_node_save push (data already persisted) "
                     f"until the real on_story_end arrives, this session's "
                     f"safety cap ({self._fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS}s), "
                     f"or the next connection's scene_ready flush")
            return
        self._do_node_exit_settle_push(node_exit)

    # Saves a chapter 1 node exit: clears the room, marks the node finished with its rewards, unlocks what follows it.
    # It tells the game, keeps the active run's entry node in step, and moves the session on to the next node.
    def _do_node_exit_data_bookkeeping(self, node_exit) -> None:
        if self._fight.current_floor_id is not None and self._fight.current_room_num is not None:
            self._fight._cleared_rooms.add((self._fight.current_floor_id, self._fight.current_room_num))
            if self._fight.account_id:
                state_store.mark_room_cleared(
                    self._fight.account_id, self._fight.current_floor_id, self._fight.current_room_num)
                self._fight.run_audit._audit("room_cleared")
        gate_session = self._fight._gate_session()
        _first_clear = state_store.mark_node_finished(self._fight.account_id, node_exit["node_id"])
        if gate_session is not None:
            gate_session.story_nodes.grant_rewards(node_exit["node_id"], _first_clear)
        self._fight.run_audit._audit("node_finished", {"node_id": node_exit["node_id"]})
        next_id = story_ch1.NEXT_MAIN_NODE_ID.get(node_exit["node_id"])
        unlock_nodes = [{"node_id": node_exit["node_id"], "state": 1}]
        if next_id:
            unlock_nodes.append({"node_id": next_id, "state": 2})
            if self._fight.account_id:
                try:
                    _ar = state_store.get_active_run(self._fight.account_id)
                    if _ar and _ar.get("chapter") == "ch1":
                        state_store.set_active_run(
                            self._fight.account_id, _ar.get("challenge_type"),
                            "ch1", _ar.get("point_id"), next_id)
                except Exception as e:
                    self._fight.log(f"[fs] active_run.entry_node sync to {next_id} "
                             f"failed (non-fatal, fallback only): {e}")
        for gap_id in story_ch1.STORY_LINE_GAP_NODE_AFTER.get(node_exit["node_id"], []):
            unlock_nodes.append({"node_id": gap_id, "state": 2})
        if gate_session is not None:
            gate_session.story_nodes.push_unlock({"nodes": unlock_nodes})
            self._fight.log(f"[fs] persisted node {node_exit['node_id']} as finished, "
                     f"pushed gs2c_chapter_node_unlock directly ({unlock_nodes})")
        else:
            self._fight.log(f"[fs] WARNING: persisted node {node_exit['node_id']} as finished, "
                     f"but no live gate session -- gs2c_chapter_node_unlock DROPPED "
                     f"({unlock_nodes})")
        try:
            self._maybe_advance_node("ch1")
        except Exception as e:
            self._fight.log(f"[fs] _maybe_advance_node(ch1) (node-exit) failed: {e}")

    # Shows the settle screen of a chapter 1 node exit and clears its pending mark.
    # A node followed by gap nodes also quits the scene and leaves the stage, which clears a stuck story screen.
    def _do_node_exit_settle_push(self, node_exit: dict) -> None:
        gate_session = self._fight._gate_session()
        if gate_session is not None:
            gate_session.story_nodes.push_save({
                "node_id": node_exit["node_id"], "result_list": [],
                "max_node_id": node_exit["node_id"],
            })
            self._fight.log(f"[fs] {node_exit.get('via', 'judge_tp')} triggered node-exit for "
                     f"node {node_exit['node_id']} ({node_exit['tag']}) -- "
                     f"pushed gs2c_chapter_node_save directly (merged-server "
                     f"mode, after gs2c_tp_room)")
        else:
            self._fight.log(f"[fs] WARNING: {node_exit.get('via', 'judge_tp')} triggered node-exit for "
                     f"node {node_exit['node_id']} ({node_exit['tag']}) but this "
                     f"account has no live gate session registered -- "
                     f"gs2c_chapter_node_save DROPPED (not pushed)")
        if gate_session is not None and story_ch1.STORY_LINE_GAP_NODE_AFTER.get(node_exit["node_id"]):
            self._push_quit_scene()
            gate_session.progress.leave()
        if self._fight.account_id:
            state_store.clear_pending_settle(self._fight.account_id, "ch1")

    # The node the player is really in at room `room_num` of floor `floor_id`, for `scope` "ch1" or "ch2".
    # A room that ends an earlier node, not cleared yet, counts as that node unless the run started past it.
    def _resolve_effective_node(self, scope: str, floor_id: int, room_num: int) -> Optional[int]:
        if floor_id is None or room_num is None:
            return None
        rd = fight_rooms.MAP_CONNECT.get(floor_id, {}).get(room_num)
        ln = rd.get("logic_num") if rd else None
        if ln is None:
            return None
        if scope == "ch1":
            owner = self._resolve_node_for_room_logic_num(floor_id, ln)
            earlier = chapter_nodes.LAST_ROOM_ID_TO_NODE.get(ln)
        elif scope == "ch2":
            owner = fight_rooms.CH2_OWNERS.get((floor_id, room_num))
            earlier = chapter_nodes.CHAPTER2.last_room_to_node.get(ln)
        else:
            return None
        if owner is None:
            owner = earlier[0] if earlier else None
        if (earlier is not None and earlier[0] != owner
                and (floor_id, room_num) not in self._fight._cleared_rooms):
            _run_start = getattr(self._fight, "_run_start_ci", None)
            _earlier_ord = (chapter_nodes.NODE_CHAIN_INDEX.get(earlier[0]) if scope == "ch1"
                            else earlier[0])
            if (_run_start is None or _earlier_ord is None
                    or _earlier_ord >= _run_start):
                return earlier[0]
        return owner

    # Moves the session's current node (`scope` "ch1" or "ch2") on to the node of the room the player is in, never backwards.
    # The gate's run state follows, so a resume starts from the same node.
    def _maybe_advance_node(self, scope: str) -> None:
        if scope not in ("ch1", "ch2"):
            return
        if self._fight.current_floor_id is None or self._fight.current_room_num is None:
            return
        target = self._resolve_effective_node(scope, self._fight.current_floor_id,
                                              self._fight.current_room_num)
        if target is None:
            return
        field = "_ch1_node_id" if scope == "ch1" else "_ch2_node_id"
        cur = getattr(self._fight, field)
        if cur == target:
            return
        if cur is not None:
            if scope == "ch1":
                if chapter_nodes.NODE_CHAIN_INDEX.get(target, -1) <= chapter_nodes.NODE_CHAIN_INDEX.get(cur, -1):
                    return
            else:
                if target <= cur:
                    return
        setattr(self._fight, field, target)
        self._fight.log(f"[fs] {scope}: current node -> {target} (room "
                 f"({self._fight.current_floor_id}, {self._fight.current_room_num}), was {cur})")
        self._fight.run_audit._audit("node", {"node_id": target, "event": "transition"})
        if scope == "ch2":
            self._fight._node_continue_seen = False
        if scope in ("ch1", "ch2"):
            gate_session = self._fight._gate_session()
            if gate_session is not None and gate_session.run_state.node_id != target:
                gate_session.moves.move_to(target, scope=scope)

    # Sends the game out of the tower to the main scene, which clears a settle story screen that is stuck.
    def _push_quit_scene(self) -> None:
        try:
            pack_args = seri.pack()
            self._fight.push("gs2c_call_scene", {
                "method": "quit_scene",
                "pack_args": pack_args,
                })
            self._fight.log("[fs] pushed gs2c_call_scene quit_scene (exit tower -> "
                     "main scene, to clear a stuck settle-story UI)")
        except Exception as e:
            self._fight.log(f"[fs] push quit_scene failed: {e}")
