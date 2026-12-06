# The scene call that carries a chapter run from one node to the next.

import time

from features.story_data import chapter2 as story_ch2, chapter3 as story_ch3
from features.room_scripts import index as room_index
import state_store
from core import seri
from core.scene_router import SceneCall


# The node continue behaviour of the door scene calls.
class NodeContinue:
    # Scene call chapter_node_continue: moves a chapter 2 or 3 run to the next node, and pushes the battle task.
    # The first call of a session only announces the arrival, and a repeat in the same room is not progress.
    # The battle task waits for the room's gating guides to finish.
    def _scene_chapter_node_continue(self, call: SceneCall) -> None:
        if call.method != "chapter_node_continue":
            return
        body = call.request.body
        push_task_now = self._defer_battle_task(self._room_gating_guides())
        self._log_reported_node(body)
        if not self._fight._node_continue_seen:
            self._fight._node_continue_seen = True
            self._node_continue_last_room = (self._fight.current_floor_id, self._fight.current_room_num)
            self._fight.log("[fs] chapter_node_continue: first occurrence "
                     "this session -- arrival ping, not a boundary, ignored")
        elif (self._fight._ch2_node_id
              and (self._fight.current_floor_id, self._fight.current_room_num)
              == self._node_continue_last_room):
            self._fight.log(f"[fs] chapter_node_continue: duplicate occurrence "
                     f"in the SAME room {self._node_continue_last_room} "
                     f"(no physical transition since the last occurrence) "
                     f"-- spurious hazard-latch re-fire, NOT treated as "
                     f"forward progress")
        elif self._fight._ch2_node_id:
            self._advance_ch2_node()
        elif self._fight._ch3_node_id:
            self._advance_ch3_node()
        if push_task_now:
            try:
                self._fight.task_banner._push_battle_task()
            except Exception as e:
                self._fight.log(f"[fs] chapter_node_continue: immediate battle_task "
                         f"push failed: {e}")

    # The guides that gate the current room's battle task, or none when the room has none or the lookup fails (logged).
    def _room_gating_guides(self) -> tuple:
        gating_ids = ()
        try:
            scene_id = self._fight.scene_state._current_scene_logic_id()
            if scene_id:
                gating_ids = room_index.GATING_GUIDES.get(
                    int(scene_id.rsplit(".", 1)[-1]), ())
        except Exception as e:
            self._fight.log(f"[fs] chapter_node_continue: ROOM_GATING_GUIDE "
                     f"lookup failed: {e}")
        return gating_ids

    # Decides whether the battle task is pushed now or waits for the room's guides, and records which it waits for.
    # `gating_ids` are the guides of the room; the answer is True when none is still unfinished.
    def _defer_battle_task(self, gating_ids: tuple) -> bool:
        finished_guides = (set(state_store.get_finished_guide_ids(self._fight.account_id))
                           if self._fight.account_id else set())
        still_pending = tuple(g for g in gating_ids if g not in finished_guides)
        if not still_pending:
            self._fight.battle_task_pending = False
            self._fight.battle_task_pending_since = None
            self._fight._battle_task_pending_guide_ids = set()
            self._fight.log(f"[fs] chapter_node_continue: room's gating guide(s) "
                     f"{gating_ids} already finished (or none for this room) "
                     f"-- pushing battle_task immediately, no defer")
            return True
        self._fight.battle_task_pending = True
        self._fight.battle_task_pending_since = time.time()
        self._fight._battle_task_pending_guide_ids = set(still_pending)
        self._fight.log(f"[fs] chapter_node_continue: deferring battle_task push "
                 f"until guide(s) {sorted(still_pending)} report "
                 f"complete (safety-net ceiling "
                 f"{self._fight.BATTLE_TASK_DEFER_SECONDS}s)")
        return False

    # Logs the node the game reported next to the nodes the server tracks; an undecodable report is logged as such.
    # `body` is the scene call's body.
    def _log_reported_node(self, body: dict) -> None:
        try:
            decoded = seri.unpack(body.get("pack_args", ""))
            reported_node_id = decoded[0] if len(decoded) > 0 else None
            self._fight.log(f"[fs] chapter_node_continue reported node_id="
                     f"{reported_node_id!r} (self._ch2_node_id="
                     f"{self._fight._ch2_node_id!r}, self._ch3_node_id="
                     f"{self._fight._ch3_node_id!r})")
        except Exception as e:
            self._fight.log(f"[fs] chapter_node_continue pack_args decode failed: {e}")

    # Moves a chapter 2 run to the next main node, if there is one, audits it and syncs the gate (a failure is logged).
    def _advance_ch2_node(self) -> None:
        next_node = story_ch2.STORY.next_main.get(self._fight._ch2_node_id)
        if next_node:
            self._node_continue_last_room = (self._fight.current_floor_id, self._fight.current_room_num)
            self._fight.log(f"[fs] chapter_node_continue: advancing ch2 "
                     f"node {self._fight._ch2_node_id} -> {next_node}")
            self._fight._ch2_node_id = next_node
            self._fight.run_audit._audit("node", {"node_id": next_node, "event": "transition"})
            try:
                gate_session = self._fight._gate_session()
                if gate_session is not None and gate_session.run_state.node_id != next_node:
                    gate_session.moves.move_to(next_node, scope="ch2")
            except Exception as e:
                self._fight.log(f"[fs] chapter_node_continue: ch2 gate-sync "
                         f"push failed: {e}")

    # Moves a chapter 3 run to the next main node, if there is one: blocks the way back to before it and audits it.
    def _advance_ch3_node(self) -> None:
        next_node = story_ch3.STORY.next_main.get(self._fight._ch3_node_id)
        if next_node:
            self._fight.log(f"[fs] chapter_node_continue: advancing ch3 "
                     f"node {self._fight._ch3_node_id} -> {next_node}")
            self._fight._ch3_node_id = next_node
            self._fight.node_exits._set_ch3_backward_tp_block(next_node)
            self._fight.run_audit._audit("node", {"node_id": next_node, "event": "transition"})
