# The kitten stages, which are open or new, and their reward tasks.

import os
from typing import Callable, Optional

import gamedata
import state_store
from core import event_tasks, task_states


# The event's tables from the game's data; empty (with a warning) if the file cannot be read.
def _load() -> dict:
    path = os.path.join(gamedata.DATA_DIR, "enki_escape.json")
    try:
        return gamedata.read_json(path)
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; Enki's Escape completion reports will time out (network failed)")
        return {}


# The whole event table: its activity id, stages and reward groups.
CONFIG = _load()
# The stages by stage id: each has the stage before it ("front_id"), its task and its reward group.
STAGES = {stage["id"]: stage for stage in CONFIG.get("stages", [])}
# The same stages by task id, to find a claimed task's stage.
STAGES_BY_TASK = {stage["task_id"]: stage for stage in CONFIG.get("stages", [])}


# The event's activity id, under which stage progress is saved.
def activity_id() -> int:
    return CONFIG["activity_id"]


# One stage as the game receives it; `passed` and `read` are the account's cleared and looked-at stage ids.
# It is new when open, not cleared and never looked at.
def stage_entry(stage: dict, passed: set, read: set) -> dict:
    stage_id, previous = stage["id"], stage.get("front_id")
    cleared = stage_id in passed
    open_now = previous is None or previous in passed
    return {"id": stage_id, "passed": cleared, "is_new": open_now and not cleared and stage_id not in read}


# Every stage, in the game's order.
def stage_list(passed: set, read: set) -> list:
    return [stage_entry(stage, passed, read) for stage in CONFIG.get("stages", [])]


# Every stage's task as the game's task list shows it.
def task_entries(passed: set, claimed: set) -> list:
    entries = []
    for stage in CONFIG.get("stages", []):
        task_id, cleared = stage["task_id"], stage["id"] in passed
        if task_id in claimed:
            task_state = task_states.CLAIMED
        else:
            task_state = task_states.CLAIMABLE if cleared else task_states.IN_PROGRESS
        entries.append({"id": task_id, "state": task_state, "progress": [{"id": task_id, "progress": 1 if cleared else 0}]})
    return entries


# Claims the tasks of cleared stages among `task_ids`. A task listed twice is paid once.
def claim_tasks(account_id: str, task_ids: list, add_item: Callable[[int, int], None]) -> tuple[dict, list]:
    claimed_before = state_store.get_enki_tasks_claimed(account_id)
    passed = state_store.get_kitten_stages_passed(account_id, activity_id())

    # The reward of a cleared stage's task, else None.
    def reward_of(task_id: int) -> Optional[list]:
        stage = STAGES_BY_TASK.get(task_id)
        if not stage or stage["id"] not in passed:
            return None
        return CONFIG["award_group_items"].get(str(stage["award_group"]), [])

    return event_tasks.claim_listed(task_ids, claimed_before, reward_of, add_item,
                                    lambda task_id: state_store.mark_enki_task_claimed(account_id, task_id))
