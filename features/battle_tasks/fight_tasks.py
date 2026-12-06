# The battle task banner of a fight: which task of the floor's chain is active, and when the next one starts.

from typing import Optional
from features.story_data import chapter1 as story_ch1
from features.fight_rooms import data as fight_rooms
from features.battle_tasks import data as task_data
from core.router import Request
from core.router import Router


# The battle task banner of one fight connection.
class BattleTaskFight:
    TOWER_101_MAIN_TASK_ID = 101101    # the task shown when a floor has none of its own: the first task of the first tower
    TOWER_101_MAIN_TASK_CONDITION_ID = 100006    # the id of the condition the progress is reported for, the number of wave kills so far

    # `fight` is the fight session whose banner this is.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to

    # Tells `router` which messages this feature answers.
    def register(self, router: Router) -> None:
        router.add("c2gs_mark_task", self._on_mark_task)

    # The story node of the room the player is in, or None when the room is not known.
    def _resolve_current_node_id(self) -> Optional[int]:
        if self._fight.current_floor_id is None or self._fight.current_room_num is None:
            return None
        room_data = fight_rooms.MAP_CONNECT.get(self._fight.current_floor_id, {}).get(self._fight.current_room_num)
        if not room_data:
            return None
        return self._fight.node_exits._resolve_node_for_room_logic_num(self._fight.current_floor_id, room_data["logic_num"])

    # Whether the room a task is bound to (`room_contace`, "room&...") lies before the first room of the current node.
    # Such a task is behind the player when a run resumes mid-chapter.
    @staticmethod
    def _is_task_room_already_passed(room_contace, current_node_first_room_id) -> bool:
        if not room_contace or current_node_first_room_id is None:
            return False
        try:
            logic_num = int(str(room_contace).split("&")[0])
        except ValueError:
            return False
        return logic_num < current_node_first_room_id

    # The task bound to the room the player is in, as (task id, description), or (None, None) when none is.
    def _match_room_task(self) -> tuple:
        floor_id = self._fight.current_floor_id
        tasks = task_data.BATTLE_TASKS_BY_FLOOR.get(floor_id) or []
        if not tasks or self._fight.current_room_num is None:
            return (None, None)
        room_data = fight_rooms.MAP_CONNECT.get(floor_id, {}).get(self._fight.current_room_num)
        if not room_data:
            return (None, None)
        current_room_id = room_data["logic_num"]
        for t in tasks:
            rc = t.get("room_contace")
            if rc and str(rc).split("&")[0] == str(current_room_id):
                return (t["task_id"], t.get("desc", ""))
        return (None, None)

    # The task the banner should show: the one bound to this room, else the one tracked on this floor, else the floor's first.
    # A tracked task of another floor is dropped, because the floor changed.
    def _select_battle_task(self) -> tuple:
        floor_id = self._fight.current_floor_id
        tasks = task_data.BATTLE_TASKS_BY_FLOOR.get(floor_id) or []
        if not tasks:
            self._fight.log(f"[fs] _select_battle_task: floor_id={floor_id} has zero real tasks")
            return (None, None)
        current_room_id = None
        if floor_id is not None and self._fight.current_room_num is not None:
            room_data = fight_rooms.MAP_CONNECT.get(floor_id, {}).get(self._fight.current_room_num)
            if room_data:
                current_room_id = room_data["logic_num"]
        self._fight.log(f"[fs] _select_battle_task: floor_id={floor_id} current_room_num={self._fight.current_room_num} "
                 f"-> resolved current_room_id={current_room_id} "
                 f"(candidates: {[(t['task_id'], t.get('room_contace')) for t in tasks]})")
        matched_id, matched_desc = self._match_room_task()
        if matched_id is not None:
            self._fight.log(f"[fs] _select_battle_task: MATCHED task_id={matched_id} "
                     f"(current_room_id={current_room_id})")
            return (matched_id, matched_desc)
        _cur_belongs_here = any(t["task_id"] == self._fight.current_task_id for t in tasks)
        if self._fight.current_task_id is not None and _cur_belongs_here:
            _cur_desc = next((t.get("desc", "") for t in tasks
                               if t["task_id"] == self._fight.current_task_id), "")
            self._fight.log(f"[fs] _select_battle_task: NO ROOM MATCH (current_room_id={current_room_id}) "
                     f"-- keeping already-tracked task_id={self._fight.current_task_id} instead of "
                     f"resetting to the chain start")
            return (self._fight.current_task_id, _cur_desc)
        if self._fight.current_task_id is not None and not _cur_belongs_here:
            self._fight.log(f"[fs] _select_battle_task: tracked task_id={self._fight.current_task_id} "
                     f"does NOT belong to floor_id={floor_id}'s own chain -- this is a "
                     f"genuine floor change, resetting to this floor's own chain start "
                     f"instead of freezing the previous floor's final task")
        first = tasks[0]
        self._fight.log(f"[fs] _select_battle_task: NO ROOM MATCH (current_room_id={current_room_id}) -- "
                 f"nothing tracked yet this session, falling back to first task_id={first['task_id']}")
        return (first["task_id"], first.get("desc", ""))

    # Sends the floor's task list: the finished tasks before the active one, then the active one, and marks it.
    # A side story machine sends its own list. A floor with no tasks gets an empty list, so the game shows no default task.
    # On chapter 2 and 3 nodes the active task is the node's own, and chapter 3 never moves back behind the tracked one.
    def _push_battle_task(self) -> None:
        side_story = self._fight.stage_machine._ss_machine()
        if side_story is not None:
            side_story.push_task_list()
            return
        if not (task_data.BATTLE_TASKS_BY_FLOOR.get(self._fight.current_floor_id) or []):
            self._push_empty_task_list()
            return
        if self._fight._ch2_node_id and self._push_node_task_list("ch2", self._fight._ch2_node_id, task_data.CH2_NODE_ACTIVE_TASK, False):
            return
        if self._fight._ch3_node_id and self._push_node_task_list("ch3", self._fight._ch3_node_id, task_data.CH3_NODE_ACTIVE_TASK, True):
            return
        self._push_generic_task_list()

    # Builds the list the game shows: `done_ids` as finished (state 3), then `active_id` as in progress (state 2).
    def _task_list_entries(self, done_ids, active_id) -> list:
        entries = [{"id": task_id, "state": 3, "progress": [], "dur_value": 0} for task_id in done_ids]
        entries.append({"id": active_id, "state": 2, "progress": [], "dur_value": 0})
        return entries

    # Sends an empty task list for a floor with no task chain, which stops the game showing the default first task.
    def _push_empty_task_list(self) -> None:
        chapter = "ch2" if self._fight._ch2_node_id else "ch3" if self._fight._ch3_node_id else "ch1"
        node_id = self._fight._ch2_node_id or self._fight._ch3_node_id or self._resolve_current_node_id()
        try:
            self._fight.push("gs2c_battle_task_list", {"task_list": [], "mark_task": 0})
            self._fight.current_task_id = None
            self._fight.log(f"[fs] _push_battle_task: {chapter} node {node_id} "
                     f"-- pushed EMPTY battle_task_list (no real task chain "
                     f"for floor {self._fight.current_floor_id}; suppresses the "
                     f"TOWER_101_MAIN_TASK_ID/'Find Ereshan' fallback)")
        except Exception as e:
            self._fight.log(f"[fs] _push_battle_task: {chapter} empty-list push failed: {e}")

    # Sends the list of a chapter 2 or 3 node: its own active task in the floor's chain; False when the node has none there.
    # `label` is "ch2" or "ch3", `active_tasks` maps nodes to their active task.
    # `keep_tracked` stops a move back behind the tracked task.
    def _push_node_task_list(self, label: str, node_id, active_tasks, keep_tracked) -> bool:
        active = active_tasks.get(node_id)
        chain_ids = [t["task_id"] for t in task_data.BATTLE_TASKS_BY_FLOOR.get(self._fight.current_floor_id) or []]
        tracked = self._fight.current_task_id
        if (keep_tracked and tracked is not None and tracked in chain_ids and active in chain_ids
                and chain_ids.index(tracked) >= chain_ids.index(active)):
            active = tracked
        if active not in chain_ids:
            self._fight.log(f"[fs] _push_battle_task: {label} node {node_id} has no "
                     f"{label.upper()}_NODE_ACTIVE_TASK entry (or its task {active} isn't in "
                     f"floor {self._fight.current_floor_id}'s chain {chain_ids}) -- falling "
                     f"through to generic resolution")
            return False
        position = chain_ids.index(active)
        self._fight.current_task_id = active
        try:
            self._fight.push("gs2c_battle_task_list", {"task_list": self._task_list_entries(chain_ids[:position], active), "mark_task": active})
            self._fight.log(f"[fs] _push_battle_task: {label} node {node_id} "
                     f"-- active task {active} (chain pos {position}/"
                     f"{len(chain_ids)}, floor={self._fight.current_floor_id}), "
                     f"pushed gs2c_battle_task_list")
        except Exception as e:
            self._fight.log(f"[fs] _push_battle_task: {label} active-task push failed: {e}")
        return True

    # Sends the list for any other floor: the task matching the room, else the tracked one, else the next after the node's start.
    def _push_generic_task_list(self) -> None:
        try:
            tasks = task_data.BATTLE_TASKS_BY_FLOOR.get(self._fight.current_floor_id) or []
            chain_ids = [t["task_id"] for t in tasks]
            task_id = self._pick_generic_task(tasks, chain_ids)
            complete_ids = chain_ids[:chain_ids.index(task_id)] if task_id in chain_ids else []
            self._fight.current_task_id = task_id
            self._fight.push("gs2c_battle_task_list", {"task_list": self._task_list_entries(complete_ids, task_id), "mark_task": task_id})
            self._fight.log(f"[fs] pushed gs2c_battle_task_list (complete={complete_ids}, "
                     f"active={task_id}, floor={self._fight.current_floor_id}, "
                     f"room_num={self._fight.current_room_num})")
        except Exception as e:
            self._fight.log(f"[fs] push battle_task failed: {e}")

    # Picks the task to show on a floor: the one bound to the room unless it is behind the tracked one.
    # Else it is the tracked one, else a resume. `tasks` are the floor's tasks in chain order and `chain_ids` their ids.
    def _pick_generic_task(self, tasks: list, chain_ids: list) -> int:
        tracked = self._fight.current_task_id
        matched_id, _ = self._match_room_task()
        regress = (matched_id is not None
                   and tracked in chain_ids
                   and matched_id in chain_ids
                   and chain_ids.index(matched_id) < chain_ids.index(tracked))
        if regress:
            self._fight.log(f"[fs] _push_battle_task: room match -> {matched_id} would "
                     f"regress below tracked {tracked} in floor "
                     f"{self._fight.current_floor_id}'s chain -- keeping tracked task")
        if matched_id is not None and not regress:
            return matched_id
        if tracked is not None and tracked in chain_ids:
            return tracked
        if tasks:
            return self._resume_task(tasks)
        task_id, _ = self._select_battle_task()
        if task_id is None:
            task_id = self.TOWER_101_MAIN_TASK_ID
            self._fight.log(f"[fs] _select_battle_task found nothing for "
                     f"floor={self._fight.current_floor_id} -- falling back to "
                     f"default task_id={task_id}")
        return task_id

    # Picks the task after the last one whose room lies behind the current node's start, else the default selection.
    # `tasks` are the floor's tasks in chain order.
    def _resume_task(self, tasks) -> int:
        current_node_id = self._resolve_current_node_id()
        current_node_info = story_ch1.NODE_TO_FLOOR.get(current_node_id) if current_node_id else None
        current_node_first_room_id = current_node_info["first_room_id"] if current_node_info else None
        resume_index = None
        for i, t in enumerate(tasks):
            if self._is_task_room_already_passed(t.get("room_contace"), current_node_first_room_id):
                resume_index = i
        if resume_index is not None and resume_index + 1 < len(tasks):
            task_id = tasks[resume_index + 1]["task_id"]
            self._fight.log(f"[fs] _push_battle_task: resuming at task_id={task_id} "
                     f"-- the task before it ({tasks[resume_index]['task_id']}) has a "
                     f"room_contace behind current node {current_node_id}'s own start "
                     f"(room {current_node_first_room_id}), no live room match this "
                     f"firing (floor={self._fight.current_floor_id})")
            return task_id
        task_id, _ = self._select_battle_task()
        if task_id is None:
            task_id = self.TOWER_101_MAIN_TASK_ID
        return task_id

    # Moves the banner to the task bound to the room just entered, when it is the next one in the floor's chain.
    # A task at or behind the tracked one is a revisit and is ignored, and so is one more than a step ahead.
    def _advance_battle_task_if_needed(self) -> None:
        if getattr(self._fight, "current_task_id", None) is None:
            return
        new_task_id, new_desc = self._match_room_task()
        if new_task_id is None or new_task_id == self._fight.current_task_id:
            return
        _chain = [t["task_id"] for t in
                  (task_data.BATTLE_TASKS_BY_FLOOR.get(self._fight.current_floor_id) or [])]
        if self._fight.current_task_id in _chain and new_task_id in _chain:
            _ci = _chain.index(self._fight.current_task_id)
            _ni = _chain.index(new_task_id)
            if _ni <= _ci:
                self._fight.log(f"[fs] _advance_battle_task_if_needed: room match -> "
                         f"task {new_task_id} is at/behind current {self._fight.current_task_id} "
                         f"in floor {self._fight.current_floor_id}'s chain -- backtrack "
                         f"revisit, NOT re-activating")
                return
            if _ni > _ci + 1:
                self._fight.log(f"[fs] _advance_battle_task_if_needed: room match -> "
                         f"task {new_task_id} (chain idx {_ni}) is >1 step past "
                         f"current {self._fight.current_task_id} (idx {_ci}) -- not "
                         f"leapfrogging intermediate task(s)")
                return
        self._advance_battle_task_to(new_task_id, new_desc)

    # Completes the tracked task and activates `new_task_id` (`new_desc` is for the log), telling the game and the run audit.
    def _advance_battle_task_to(self, new_task_id: int, new_desc: str = "") -> None:
        if getattr(self._fight, "current_task_id", None) is None:
            return
        try:
            old_task_id = self._fight.current_task_id
            task_list = [
                {
                    "id": old_task_id,
                    "state": 3,
                    "progress": [],
                    "dur_value": 0,
                },
                {
                    "id": new_task_id,
                    "state": 2,
                    "progress": [],
                    "dur_value": 0,
                },
            ]
            self._fight.current_task_id = new_task_id
            self._fight.push("gs2c_battle_task_list", {"task_list": task_list, "mark_task": new_task_id})
            self._fight.run_audit._audit("task", {"from": old_task_id, "to": new_task_id,
                                 "desc": new_desc})
            self._fight.log(f"[fs] advanced battle_task: {old_task_id} -> COMPLETE, "
                     f"{new_task_id} -> RECEIVE (desc={new_desc!r}, "
                     f"room_num={self._fight.current_room_num})")
        except Exception as e:
            self._fight.log(f"[fs] advance battle_task failed: {e}")

    # Completes the tracked task when `event` ("fight_end" of a room or "story_end" of a story) is the one the data names for it.
    # The next task of the chain is then activated; the last task of a floor has none to go to.
    def _check_event_task_completion(self, event: dict, **kwargs) -> None:
        task_id = getattr(self._fight, "current_task_id", None)
        if task_id is None:
            return
        floor_triggers = task_data.BATTLE_TASK_COMPLETION_TRIGGERS.get(self._fight.current_floor_id)
        if not floor_triggers:
            return
        trigger = floor_triggers.get(task_id)
        if not trigger or trigger.get("event") != event:
            return
        if event == "fight_end":
            if kwargs.get("room_logic_num") != trigger.get("room_logic_num"):
                return
        elif event == "story_end":
            if kwargs.get("story_id") != trigger.get("story_id"):
                return
        else:
            return
        tasks = task_data.BATTLE_TASKS_BY_FLOOR.get(self._fight.current_floor_id) or []
        task_ids = [t["task_id"] for t in tasks]
        try:
            idx = task_ids.index(task_id)
        except ValueError:
            return
        if idx + 1 >= len(tasks):
            self._fight.log(f"[fs] _check_event_task_completion: task_id={task_id} "
                     f"completed via real {event} trigger, but it's the last "
                     f"task in floor={self._fight.current_floor_id}'s chain -- nothing "
                     f"to advance to")
            return
        next_task = tasks[idx + 1]
        self._fight.log(f"[fs] _check_event_task_completion: task_id={task_id} "
                 f"completed via real {event} trigger (floor="
                 f"{self._fight.current_floor_id}) -- advancing")
        self._advance_battle_task_to(next_task["task_id"], next_task.get("desc", ""))

    # Completes the tracked task when the game reports it done, and activates the next one of the floor's chain.
    # A report of another task is ignored, as the server's own order is the one that counts.
    def _handle_complete_task_report(self, reported_task_id: int) -> None:
        task_id = getattr(self._fight, "current_task_id", None)
        if task_id is None:
            self._fight.log(f"[fs] complete_task report (task_id={reported_task_id}) -- "
                     f"nothing currently tracked, ignoring")
            return
        if reported_task_id != task_id:
            self._fight.log(f"[fs] complete_task report (task_id={reported_task_id}) does "
                     f"not match currently-tracked task_id={task_id} -- ignoring "
                     f"(not forcing an out-of-sequence jump)")
            return
        tasks = task_data.BATTLE_TASKS_BY_FLOOR.get(self._fight.current_floor_id) or []
        task_ids = [t["task_id"] for t in tasks]
        try:
            idx = task_ids.index(task_id)
        except ValueError:
            self._fight.log(f"[fs] complete_task report: task_id={task_id} not found in "
                     f"floor={self._fight.current_floor_id}'s own task chain -- ignoring")
            return
        if idx + 1 >= len(tasks):
            self._fight.log(f"[fs] complete_task report: task_id={task_id} completed, but "
                     f"it's the last task in floor={self._fight.current_floor_id}'s chain "
                     f"-- nothing to advance to")
            return
        next_task = tasks[idx + 1]
        self._fight.log(f"[fs] complete_task report: task_id={task_id} completed via REAL "
                 f"client report (floor={self._fight.current_floor_id}) -- advancing")
        self._advance_battle_task_to(next_task["task_id"], next_task.get("desc", ""))

    # Sends the tracked task's progress, the number of waves of enemies killed so far.
    # Nothing is sent before the task list was, or the game would show an "Accept Quest" popup too early.
    def _push_battle_task_progress(self) -> None:
        if getattr(self._fight, "current_task_id", None) is None:
            self._fight.log("[fs] _push_battle_task_progress: current_task_id not yet "
                     "established (gs2c_battle_task_list not sent) -- skipping "
                     "to avoid a premature 'Accept Quest' popup")
            return
        try:
            task_id = self._fight.current_task_id
            task = {
                "id": task_id,
                "state": 2,
                "progress": [
                    {"id": self.TOWER_101_MAIN_TASK_CONDITION_ID, "progress": self._fight.wave_kill_count},
                ],
                "dur_value": 0,
            }
            self._fight.push("gs2c_battle_task_info", {"task": task})
            self._fight.log(f"[fs] pushed gs2c_battle_task_info (task_id={task_id}, "
                     f"condition {self.TOWER_101_MAIN_TASK_CONDITION_ID} progress="
                     f"{self._fight.wave_kill_count})")
        except Exception as e:
            self._fight.log(f"[fs] push battle_task_info failed: {e}")

    # Whether the tracked task is bound to room `rk` (floor, room number), or to a task in an unbroken run with the room's own.
    def _room_in_task_phase(self, rk: tuple) -> bool:
        tid = getattr(self._fight, "current_task_id", None)
        lid = (fight_rooms.MAP_CONNECT.get(rk[0], {}).get(rk[1]) or {}).get("logic_num")
        if tid is None or lid is None:
            return False
        block, started = [], False
        for tr in task_data.BATTLE_TASKS_BY_FLOOR.get(rk[0], []):
            bound = str(tr.get("room_contace", "")).split("&")[0] == str(lid)
            if bound:
                started = True
                block.append(tr.get("task_id"))
            elif started:
                break
        return tid in block

    # Answers the game marking a task by sending back the task the server tracks, so the game follows the server.
    def _on_mark_task(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        requested_task_id = body.get("task_id") if body else None
        authoritative_task_id = getattr(self._fight, "current_task_id", None) or self.TOWER_101_MAIN_TASK_ID
        _ssm_m = self._fight.stage_machine._ss_machine()
        if _ssm_m is not None:
            authoritative_task_id = _ssm_m.track_task_id or requested_task_id or authoritative_task_id
        self._fight.log(f"[fs] c2gs_mark_task requested_task_id={requested_task_id} -- "
                 f"resyncing client to authoritative current_task_id={authoritative_task_id}")
        if session_id is not None:
            self._fight.send_reply("c2gs_mark_task", session_id, {"errcode": 0}, proto_id)
        try:
            self._fight.push("gs2c_update_mark_task", {"task_id": authoritative_task_id})
            self._fight.log(f"[fs] pushed gs2c_update_mark_task (task_id={authoritative_task_id})")
        except Exception as e:
            self._fight.log(f"[fs] push gs2c_update_mark_task failed: {e}")
        return
