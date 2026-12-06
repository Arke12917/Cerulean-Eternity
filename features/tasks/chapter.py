# The story chapter tasks: clearing a chapter's key stage completes its task.

from typing import Optional
import os

import gamedata
import state_store
from core import event_tasks, task_states

PATH = os.path.join(gamedata.DATA_DIR, "chapter_progress_tasks.json")    # the table of chapter tasks
# Task id -> the story stage that completes it and its reward as (item, count). A missing table stops the server.
TASKS = {int(task_id): {"node_id": task["node_id"], "items": [tuple(item) for item in task["items"]]}
         for task_id, task in gamedata.read_json(PATH)["tasks"].items()}


# Every chapter task as the game's task list shows it.
def entries(account_id: str) -> list:
    claimed = set(state_store.get_chapter_tasks_claimed(account_id) if account_id else [])
    finished = set(state_store.get_finished_node_ids(account_id) if account_id else [])
    return [task_states.entry(task_id, task_id in claimed, task["node_id"] in finished,
                              1 if task["node_id"] in finished else 0)
            for task_id, task in TASKS.items()]


# The tasks a story stage completes.
def tasks_for_stage(stage: int) -> set:
    return {task_id for task_id, task in TASKS.items() if task["node_id"] == stage}


# Claims the requested chapter tasks whose stage is cleared. Returns ({item: count}, claimed ids).
def claim(account_id: str, task_ids: list) -> tuple[dict, list]:
    if not account_id:
        return {}, []
    finished = set(state_store.get_finished_node_ids(account_id))

    # A task's reward if its stage is cleared.
    def reward_of(task_id: int) -> Optional[list]:
        task = TASKS.get(task_id)
        return task["items"] if task and task["node_id"] in finished else None

    return event_tasks.claim_listed(
        task_ids, set(state_store.get_chapter_tasks_claimed(account_id)), reward_of,
        lambda item, count: event_tasks.add_to_account(state_store, account_id, item, count),
        lambda task_id: state_store.mark_chapter_task_claimed(account_id, task_id))
