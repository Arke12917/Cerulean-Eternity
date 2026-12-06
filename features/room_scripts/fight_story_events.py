# The story and timeline events of a room: what meeting one finishes, audits or releases.

from typing import Optional
from features.story_data import chapter3 as story_ch3
from features.fight_rooms import data as fight_rooms
from features.room_scripts import kinds as room_kinds
from core import seri
from core.scene_router import SceneCall


# The story event behaviour of the scene saves.
class StoryEvents:
    # Scene calls on_timeline_start, on_timeline_end, on_story_begin and on_story_end: follows the stories and timelines.
    # A story begin or end meets finish conditions and audit events; a story end also releases a node exit that waited for it.
    def _scene_on_timeline_start_etc(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method not in ("on_timeline_start", "on_timeline_end", "on_story_begin", "on_story_end"):
            return
        decoded_args = None
        try:
            decoded_args = seri.unpack(body.get("pack_args", ""))
            self._fight.log(f"[fs] DIAG {method} decoded pack_args: {decoded_args}")
        except Exception as e:
            self._fight.log(f"[fs] DIAG {method} pack_args decode failed: {e}")
        story_id = decoded_args[0] if decoded_args else None
        if method == "on_story_begin":
            self._story_began(story_id)
        elif method == "on_story_end":
            self._story_ended(story_id, decoded_args)
        elif method == "on_timeline_end":
            self._timeline_ended(story_id)

    # Meets the finish condition of kind `finish_kind` for a story or timeline; a failure is logged and does not stop the call.
    # `story_id` is the story or timeline and `method` the scene call, for the log.
    def _finish_story_event(self, finish_kind: int, story_id, method: str) -> None:
        try:
            self._fight.scene_state._finish_event(finish_kind, story_id)
        except Exception as e:
            self._fight.log(f"[fs] derived finish-condition check failed "
                     f"({method} handling still proceeds): {e}")

    # A story begins: it is marked active, a side story machine is told, the finish condition is met and the event audited.
    # `story_id` is the story, or None when the call named none.
    def _story_began(self, story_id) -> None:
        self._fight._story_active = True
        machine = self._fight.stage_machine._ss_machine()
        if machine is not None and story_id is not None and hasattr(machine, "on_story_begin"):
            try:
                machine.on_story_begin(story_id)
            except Exception as e:
                self._fight.log(f"[fs] story-chapter on_story_begin failed (handling still proceeds): {e}")
        if story_id is not None:
            self._finish_story_event(fight_rooms.FINISH_STORY_BEGIN, story_id, "on_story_begin")
            self._fight.run_audit._audit_event_fired(room_kinds.Event.STORY_BEGIN, story_id=story_id)

    # A story ends: it is no longer active, the finish condition is met, and what waited for it is released.
    # That is a node exit (or a repeat of its settle push), a chapter 3 room held at a shared boundary, and the story's task.
    # `story_id` is the story and `decoded_args` the call's arguments, whose second is the step.
    def _story_ended(self, story_id, decoded_args) -> None:
        self._fight._story_active = False
        step = (decoded_args[1] if decoded_args
                and len(decoded_args) > 1 else None)
        if story_id is not None:
            self._finish_story_event(fight_rooms.FINISH_STORY_END, story_id, "on_story_end")
            self._fight.run_audit._audit_event_fired(room_kinds.Event.STORY_END, story_id=story_id)
        if self._fight._pending_node_exit is not None:
            self._release_node_exit(story_id, step)
        elif self._is_repeated_story_end(story_id, step):
            self._repeat_settle_push(story_id, step)
        if self._fight._pending_ch3_shared_boundary_room is not None:
            self._release_shared_boundary()
        if story_id is not None:
            try:
                self._fight.task_banner._check_event_task_completion("story_end", story_id=story_id)
            except Exception as e:
                self._fight.log(f"[fs] event-based task completion check failed "
                         f"(on_story_end handling still proceeds): {e}")

    # A timeline ends: the finish condition is met and the event audited.
    # `story_id` is the timeline, or None when the call named none.
    def _timeline_ended(self, story_id) -> None:
        if story_id is not None:
            self._finish_story_event(fight_rooms.FINISH_TIMELINE_END, story_id, "on_timeline_end")
            self._fight.run_audit._audit_event_fired(room_kinds.Event.PLAY_TIMELINE_END, timeline=story_id)

    # Pushes the node exit that waited for the story to end, by the kind of node; an ordinary node remembers what it pushed.
    # The memory lets a repeat of the same story end send the push again once. `story_id` and `step` identify the story end.
    def _release_node_exit(self, story_id, step) -> None:
        node_exit = self._fight._pending_node_exit
        self._fight._pending_node_exit = None
        self._fight._pending_node_exit_defer_started = None
        self._fight.log(f"[fs] node-exit defer released (real "
                 f"on_story_end arrived) -- pushing gs2c_"
                 f"chapter_node_save/unlock now for node "
                 f"{node_exit['node_id']} ({node_exit['tag']})")
        if node_exit.get("sc"):
            self._fight.stage_machine._ss_machine().do_node_exit(node_exit)
        elif node_exit.get("ch2"):
            self._fight.node_exits._do_ch2_node_exit_bookkeeping(node_exit)
        elif node_exit.get("ch3"):
            self._fight.node_exits._do_ch3_node_exit_bookkeeping(node_exit)
        else:
            self._fight.node_exits._do_node_exit_settle_push(node_exit)
            self._last_settle_push_signal = (story_id, step, node_exit)
            self._last_settle_push_retried = False

    # Whether this story end repeats the one that released a node exit, which has not been repeated for yet.
    # `story_id` and `step` identify the story end.
    def _is_repeated_story_end(self, story_id, step: Optional[str]) -> bool:
        return (self._last_settle_push_signal is not None
                and not self._last_settle_push_retried
                and self._last_settle_push_signal[0] == story_id
                and self._last_settle_push_signal[1] == step)

    # Pushes the settle of the remembered node exit a second time, once, as the game repeated the story end.
    # `story_id` and `step` identify the story end, for the log.
    def _repeat_settle_push(self, story_id, step) -> None:
        signal_exit = self._last_settle_push_signal[2]
        self._last_settle_push_retried = True
        self._fight.log(f"[fs] DUPLICATE on_story_end for the same "
                 f"(story_id={story_id}, step={step}) that "
                 f"already released a node-exit -- re-pushing "
                 f"gs2c_chapter_node_save for node "
                 f"{signal_exit['node_id']} ({signal_exit['tag']}) "
                 f"as a signal-driven retry")
        self._fight.node_exits._do_node_exit_settle_push(signal_exit)

    # Releases the chapter 3 room that was held at a shared boundary until the story ended: it counts as cleared and passed.
    # A node that leads to a gap gets only the pass status; the others also get their exit door points.
    def _release_shared_boundary(self) -> None:
        floor_id, room_num = self._fight._pending_ch3_shared_boundary_room
        self._fight._pending_ch3_shared_boundary_room = None
        self._fight._pending_ch3_shared_boundary_defer_started = None
        self._fight.fight_end_seen = True
        self._fight._cleared_rooms.add((floor_id, room_num))
        self._fight.transitions._push_room_pass_status(1)
        if story_ch3.STORY.gap_after.get(self._fight._ch3_node_id):
            self._fight.log(f"[fs] ch3 shared-boundary defer released for "
                     f"room {room_num} -- node {self._fight._ch3_node_id} exits "
                     f"to settle/menu (gap-node successor); "
                     f"room_pass_status only, no exit-TP")
        else:
            self._fight.transitions._push_create_room_tp_points()
            self._fight.log(f"[fs] ch3 shared-boundary settle defer released "
                     f"(real on_story_end arrived) -- pushing room_pass_"
                     f"status/TPs now for room {room_num}")
