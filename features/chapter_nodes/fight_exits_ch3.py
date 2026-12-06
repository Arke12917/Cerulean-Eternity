# The chapter 3 node exits of a fight.

import time

from features.story_data import chapter1 as story_ch1, chapter3 as story_ch3
from features.chapter_nodes import data as chapter_nodes
import state_store


# The chapter 3 part of the node exits.
class Chapter3Exits:
    # Sets the transition chapter 3 must not take back from `node_id`'s first room, on morph floors where two nodes share it.
    # Anywhere else nothing is blocked.
    def _set_ch3_backward_tp_block(self, node_id: int) -> None:
        _ci = story_ch3.STORY.node_floors.get(node_id) or {}
        _sm, _frn, _frid = (_ci.get("scene_map"), _ci.get("first_room_num"),
                            _ci.get("first_room_id"))
        if (_sm in story_ch3.MORPH_FLOORS
                and chapter_nodes._ch3_shared_first_room_pred(node_id) is not None
                and _sm is not None and _frn is not None and _frid is not None):
            self._fight._ch3_no_backward_tp = ((_sm, _frn), _frid)
        else:
            self._fight._ch3_no_backward_tp = None

    # Moves chapter 3's session node on to the next one when the player walks into its first room, this one finished.
    # A floor-cumulative re-walk that has not cleared its entry room yet stays on the node.
    def _maybe_advance_ch3_node(self) -> None:
        if (not self._fight._ch3_node_id or self._fight.current_floor_id is None
                or self._fight.current_room_num is None):
            return
        _nxt = story_ch3.STORY.next_main.get(self._fight._ch3_node_id)
        if _nxt is None or _nxt == self._fight._ch3_node_id:
            return
        _rd = story_ch1.MAP_CONNECT.get(
            self._fight.current_floor_id, {}).get(self._fight.current_room_num)
        _ln = _rd.get("logic_num") if _rd else None
        _nfr = (story_ch3.STORY.node_floors.get(_nxt) or {}).get("first_room_id")
        if _ln is None or _nfr is None or _ln != _nfr:
            return
        _session_done = (self._fight.account_id and self._fight._ch3_node_id
                         in state_store.get_finished_node_ids(self._fight.account_id))
        if not _session_done:
            return
        _fc_entry_frn = (story_ch3.STORY.node_floors.get(self._fight._ch3_fc_entry) or {}
                         ).get("first_room_num")
        if (self._fight._ch3_floor_cumulative
                and self._fight._ch3_fc_entry == self._fight._ch3_node_id
                and self._fight.current_room_num == _fc_entry_frn
                and (self._fight.current_floor_id, self._fight.current_room_num)
                not in self._fight._cleared_rooms):
            self._fight.log(f"[fs] ch3: NOT advancing {self._fight._ch3_node_id} -> {_nxt} -- "
                     f"floor-cumulative re-walk in progress, entered node's "
                     f"own first room {self._fight.current_room_num} not re-cleared "
                     f"yet this session")
            return
        self._fight.log(f"[fs] ch3: walked forward from finished node {self._fight._ch3_node_id} "
                 f"into node {_nxt}'s first room (logic_num {_ln}) -- advancing "
                 f"_ch3_node_id {self._fight._ch3_node_id} -> {_nxt}")
        self._fight._ch3_node_id = _nxt
        self._set_ch3_backward_tp_block(_nxt)
        self._fight.run_audit._audit("node", {"node_id": _nxt, "event": "transition"})

    # Handles the exit of a chapter 3 node: adopts the next node when the session's is finished, then saves it once per session.
    # An exit for another node is a shared boundary room, which only opens the room's exits.
    # An active story defers the save until it ends.
    def _handle_ch3_node_exit(self, node_exit: dict) -> None:
        node_id = node_exit["node_id"]
        tag = node_exit["tag"]
        if self._fight._ch3_node_id and node_id != self._fight._ch3_node_id:
            if self._is_ch3_boundary_exit_ignored(node_id, tag):
                return
        if node_id in self._fight._node_save_pushed_this_session:
            self._fight.log(f"[fs] ch3 node-exit for node {node_id} ({tag}) -- already "
                     f"pushed this session, not re-triggering")
            return
        self._fight._node_save_pushed_this_session.add(node_id)
        if self._fight._story_active:
            self._fight._pending_node_exit = {"node_id": node_id, "tag": tag, "ch3": True}
            self._fight._pending_node_exit_defer_started = time.time()
            self._fight.log(f"[fs] ch3 node-exit for node {node_id} ({tag}) -- a story "
                     f"is active, deferring gs2c_chapter_node_save/unlock until "
                     f"on_story_end (safety cap {self._fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS}s)")
            return
        self._do_ch3_node_exit_bookkeeping({"node_id": node_id, "tag": tag})

    # Judges an exit of a node other than the one played, and answers True when it is only a shared boundary room to ignore.
    # The finished session node's successor becomes the session node, and the unfinished predecessor is settled as it is.
    # A boundary room is opened unless the predecessor it belongs to is finished.
    def _is_ch3_boundary_exit_ignored(self, node_id: int, tag: str) -> bool:
        is_forward = (story_ch3.STORY.next_main.get(self._fight._ch3_node_id) == node_id)
        session_done = (self._fight.account_id and self._fight._ch3_node_id
                        in state_store.get_finished_node_ids(self._fight.account_id))
        is_predecessor = story_ch3.STORY.next_main.get(node_id) == self._fight._ch3_node_id
        predecessor_done = (self._fight.account_id
                            and node_id in state_store.get_finished_node_ids(self._fight.account_id))
        if is_forward and session_done:
            self._fight.log(f"[fs] ch3 node-exit: node {node_id} ({tag}) is the forward "
                     f"successor of finished session node {self._fight._ch3_node_id} -- "
                     f"adopting it and settling")
            self._fight._ch3_node_id = node_id
            self._set_ch3_backward_tp_block(node_id)
            self._fight.run_audit._audit("node", {"node_id": node_id, "event": "transition"})
            return False
        if is_predecessor and not predecessor_done:
            self._fight.log(f"[fs] ch3 node-exit: node {node_id} ({tag}) is the "
                     f"unfinished predecessor of session node {self._fight._ch3_node_id} "
                     f"-- shared-boundary settle, proceeding")
            return False
        self._fight.log(f"[fs] ch3 node-exit: ignoring exit for node {node_id} "
                 f"({tag}) -- this fight was entered for node "
                 f"{self._fight._ch3_node_id}; shared boundary room, not a real exit")
        if not (is_predecessor and predecessor_done):
            self._open_ch3_boundary_room()
        return True

    # Opens the exits of a shared boundary room the first time it is crossed, or holds that back until the active story ends.
    def _open_ch3_boundary_room(self) -> None:
        if (not self._fight.fight_end_seen and self._fight.current_floor_id is not None
                and self._fight.current_room_num is not None):
            if self._fight._story_active:
                self._fight._pending_ch3_shared_boundary_room = (
                    self._fight.current_floor_id, self._fight.current_room_num)
                self._fight._pending_ch3_shared_boundary_defer_started = time.time()
                self._fight.log(f"[fs] ch3 node-exit: shared-boundary room "
                         f"{self._fight.current_room_num} -- a story is active, "
                         f"deferring room_pass_status/TP creation until "
                         f"on_story_end (safety cap "
                         f"{self._fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS}s)")
                return
            self._fight.fight_end_seen = True
            self._fight._cleared_rooms.add(
                (self._fight.current_floor_id, self._fight.current_room_num))
            self._fight.transitions._push_room_pass_status(1)
            self._fight.transitions._push_create_room_tp_points()
            self._fight.log(f"[fs] ch3 node-exit: shared-boundary room "
                     f"{self._fight.current_room_num} finished for session node "
                     f"{self._fight._ch3_node_id} -- opened room_tp_open + exit "
                     f"TPs")

    # Saves a chapter 3 node exit: marks it finished with its rewards, refreshes the journey events and pushes the node save.
    # It unlocks the next node and the gap nodes, and leaves the stage when gap nodes follow.
    def _do_ch3_node_exit_bookkeeping(self, node_exit: dict) -> None:
        node_id = node_exit["node_id"]
        tag = node_exit["tag"]
        gate_session = self._fight._gate_session()
        if self._fight.account_id:
            _first_clear = state_store.mark_node_finished(self._fight.account_id, node_id)
            if gate_session is not None:
                gate_session.story_nodes.grant_rewards(node_id, _first_clear)
        if gate_session is not None:
            try:
                gate_session.journey_events.refresh()
            except Exception as e:
                self._fight.log(f"[fs] ch3 node-exit: journey-event refresh failed "
                         f"(node-exit still proceeds): {e}")
        if gate_session is not None:
            gate_session.story_nodes.push_save({
                "node_id": node_id, "result_list": [],
                "max_node_id": node_id,
            })
            self._fight.log(f"[fs] ch3 node-exit: pushed gs2c_chapter_node_save "
                     f"(node_id={node_id}, {tag})")
        else:
            self._fight.log(f"[fs] WARNING: ch3 node-exit for node {node_id} ({tag}) "
                     f"-- no live gate session, gs2c_chapter_node_save DROPPED")
        next_id = story_ch3.STORY.next_main.get(node_id)
        unlock_nodes = [{"node_id": node_id, "state": 1}]
        if next_id:
            unlock_nodes.append({"node_id": next_id, "state": 2})
        for gap_id in story_ch3.STORY.gap_after.get(node_id, []):
            unlock_nodes.append({"node_id": gap_id, "state": 2})
        if gate_session is not None:
            gate_session.story_nodes.push_unlock({"nodes": unlock_nodes})
            self._fight.log(f"[fs] ch3 node-exit: persisted node {node_id} ({tag}) "
                     f"finished, pushed gs2c_chapter_node_unlock ({unlock_nodes})")
        else:
            self._fight.log(f"[fs] WARNING: ch3 node-exit persisted node {node_id} "
                     f"({tag}) but no live gate session -- unlock DROPPED")
        if gate_session is not None and story_ch3.STORY.gap_after.get(node_id):
            gate_session.progress.leave()
