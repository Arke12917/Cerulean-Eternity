# The chapter 2 node exits of a fight.

import time

from features.story_data import chapter2 as story_ch2
from features.fight_rooms import data as fight_rooms
import state_store


# The chapter 2 part of the node exits.
class Chapter2Exits:
    # Handles the exit of a chapter 2 node: finishes the room if it ended early, then saves the node once per session.
    # An exit for a node other than the one being played is a shared boundary room, so it only opens the room's exits.
    # An active story defers the save until it ends.
    def _handle_ch2_node_exit(self, node_exit: dict) -> None:
        node_id = node_exit["node_id"]
        tag = node_exit["tag"]
        if self._fight.current_floor_id is not None and self._fight.current_room_num is not None:
            self._finish_premature_room()
        if self._fight._ch2_node_id and node_id != self._fight._ch2_node_id:
            if self._is_boundary_exit_ignored(node_id, tag):
                return
        if node_id in self._fight._node_save_pushed_this_session:
            self._fight.log(f"[fs] ch2 node-exit for node {node_id} ({tag}) -- "
                     f"gs2c_chapter_node_save already pushed this session, "
                     f"not re-triggering (within-session revisit / dup signal)")
            return
        self._fight._node_save_pushed_this_session.add(node_id)
        if self._fight._story_active:
            self._defer_ch2_node_exit(node_id, tag)
            return
        self._do_ch2_node_exit_bookkeeping({"node_id": node_id, "tag": tag})

    # Marks the current room cleared when it is a room whose fight ends early and the crossing now proves it was finished.
    def _finish_premature_room(self) -> None:
        room_key = (self._fight.current_floor_id, self._fight.current_room_num)
        logic_num = story_ch2.STORY.map_connect.get(room_key[0], {}).get(
            room_key[1], {}).get("logic_num")
        if (logic_num in story_ch2.PREMATURE_FINISH_ROOMS
                and room_key not in self._fight._cleared_rooms):
            self._fight.fight_end_seen = True
            self._fight._cleared_rooms.add(room_key)
            if self._fight.account_id:
                state_store.mark_room_cleared(
                    self._fight.account_id, room_key[0], room_key[1])
                self._fight.run_audit._audit("room_cleared")
            self._fight.scene_sync._push_clear_onenter_managed_walls()
            self._fight.transitions._push_room_pass_status(1)
            self._fight.log(f"[fs] ch2 node-exit: room_id={logic_num} "
                     f"(_CH2_PREMATURE_FINISH_HAZARD_ROOMS member) genuinely "
                     f"finished via this real node-settle-on-TP crossing -- "
                     f"marking room_cleared/pushing room_pass_status now "
                     f"(deferred by the fight_end handler's own guard)")

    # Judges an exit of a node other than the one played, and answers True when it is only a shared boundary room to ignore.
    # The finished session node's successor becomes the session node, and the unfinished predecessor is settled as it is.
    def _is_boundary_exit_ignored(self, node_id: int, tag: str) -> bool:
        is_predecessor = story_ch2.STORY.next_main.get(node_id) == self._fight._ch2_node_id
        predecessor_room = fight_rooms.ch2_last_room(node_id)
        predecessor_done = predecessor_room is not None and predecessor_room in self._fight._cleared_rooms
        is_forward = (story_ch2.STORY.next_main.get(self._fight._ch2_node_id) == node_id)
        session_room = fight_rooms.ch2_last_room(self._fight._ch2_node_id)
        session_done = session_room is not None and session_room in self._fight._cleared_rooms
        if is_forward and session_done:
            self._fight.log(f"[fs] ch2 node-exit: node {node_id} ({tag}) is the "
                     f"forward successor of already-finished session node "
                     f"{self._fight._ch2_node_id} -- player walked in without a "
                     f"fresh challenge_episode; adopting it as the session "
                     f"node and settling")
            self._fight._ch2_node_id = node_id
            self._fight.run_audit._audit("node", {"node_id": node_id, "event": "transition"})
            self._fight._node_continue_seen = False
            return False
        if is_predecessor and not predecessor_done:
            self._fight.log(f"[fs] ch2 node-exit: node {node_id} ({tag}) is the "
                     f"unfinished predecessor of session node {self._fight._ch2_node_id} "
                     f"-- its shared-boundary story legitimately settles it, "
                     f"proceeding")
            return False
        self._fight.log(f"[fs] ch2 node-exit: ignoring exit for node {node_id} "
                 f"({tag}) -- this fight was entered for node "
                 f"{self._fight._ch2_node_id}; shared boundary room, not a real exit")
        self._open_boundary_room()
        return True

    # Opens the exits of a shared boundary room the first time it is crossed: passes the room and creates its exit points.
    def _open_boundary_room(self) -> None:
        if (not self._fight.fight_end_seen and self._fight.current_floor_id is not None
                and self._fight.current_room_num is not None):
            self._fight.fight_end_seen = True
            self._fight._cleared_rooms.add(
                (self._fight.current_floor_id, self._fight.current_room_num))
            self._fight.transitions._push_room_pass_status(1)
            self._fight.transitions._push_create_room_tp_points()
            self._fight.log(f"[fs] ch2 node-exit: shared-boundary room "
                     f"{self._fight.current_room_num} finished for session node "
                     f"{self._fight._ch2_node_id} -- opened room_tp_open + created "
                     f"exit TPs so the player can proceed")

    # Holds the exit of node `node_id` (named `tag`) back until the active story ends, and saves it as a pending settle.
    def _defer_ch2_node_exit(self, node_id, tag) -> None:
        self._fight._pending_node_exit = {"node_id": node_id, "tag": tag, "ch2": True}
        self._fight._pending_node_exit_defer_started = time.time()
        if self._fight.account_id:
            state_store.set_pending_settle(self._fight.account_id, "ch2", node_id, tag)
        self._fight.log(f"[fs] ch2 node-exit for node {node_id} ({tag}) -- a story "
                 f"is active, deferring gs2c_chapter_node_save/unlock until "
                 f"on_story_end (safety cap {self._fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS}s), "
                 f"this session's safety cap, or the next connection's "
                 f"scene_ready flush")

    # Saves a chapter 2 node exit: pushes the node save, marks it finished with its rewards and unlocks what follows it.
    # It also queues the air wave group close and moves the session's node on.
    def _do_ch2_node_exit_bookkeeping(self, node_exit: dict) -> None:
        node_id = node_exit["node_id"]
        tag = node_exit["tag"]
        self._fight.scene_state._maybe_queue_air_wave_group_close(
            self._fight.current_floor_id, self._fight.current_room_num, f"node {node_id} ({tag}) exit")
        gate_session = self._fight._gate_session()
        if gate_session is not None:
            gate_session.story_nodes.push_save({
                "node_id": node_id, "result_list": [],
                "max_node_id": node_id,
            })
            self._fight.log(f"[fs] ch2 node-exit: pushed gs2c_chapter_node_save "
                     f"(node_id={node_id}, {tag})")
        else:
            self._fight.log(f"[fs] WARNING: ch2 node-exit for node {node_id} ({tag}) "
                     f"-- no live gate session, gs2c_chapter_node_save DROPPED")
        if self._fight.account_id:
            _first_clear = state_store.mark_node_finished(self._fight.account_id, node_id)
            if gate_session is not None:
                gate_session.story_nodes.grant_rewards(node_id, _first_clear)
            self._fight.run_audit._audit("node_finished", {"node_id": node_id})
        next_id = story_ch2.STORY.next_main.get(node_id)
        unlock_nodes = [{"node_id": node_id, "state": 1}]
        if next_id:
            unlock_nodes.append({"node_id": next_id, "state": 2})
        for gap_id in story_ch2.STORY.gap_after.get(node_id, []):
            unlock_nodes.append({"node_id": gap_id, "state": 2})
        if gate_session is not None:
            gate_session.story_nodes.push_unlock({"nodes": unlock_nodes})
            self._fight.log(f"[fs] ch2 node-exit: persisted node {node_id} ({tag}) "
                     f"finished, pushed gs2c_chapter_node_unlock ({unlock_nodes})")
        else:
            self._fight.log(f"[fs] WARNING: ch2 node-exit persisted node {node_id} "
                     f"({tag}) finished but no live gate session -- "
                     f"gs2c_chapter_node_unlock DROPPED ({unlock_nodes})")
        try:
            self._maybe_advance_node("ch2")
        except Exception as e:
            self._fight.log(f"[fs] _maybe_advance_node(ch2) (node-exit) failed: {e}")
        if self._fight.account_id:
            state_store.clear_pending_settle(self._fight.account_id, "ch2")
