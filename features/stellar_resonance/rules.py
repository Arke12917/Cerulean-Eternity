# Stellar Resonance stage records, rewards and event tasks.

from typing import Optional
import state_store
from core import event_tasks, task_states
from features.stellar_resonance import data


# A stage as its slot on the event screen shows it. `slot` is its number from 1.
def slot_entry(account_id: str, stage: int) -> dict:
    saved = state_store.get_version_episode_state(account_id) if account_id else {"episodes": {}}
    record = saved["episodes"].get(str(stage)) or {}
    return {"id": data.SLOTS.index(stage) + 1, "episode_id": stage,
            "entry": data.ENTRY_ROWS.get(stage, data.DEFAULT_ENTRY_ROW),
            "is_pass": bool(record.get("is_pass")), "refresh_time": 0}


# A stage's coin reward as (item, count), times the reward multiple picked when the stage was started.
def reward(stage: int, multiple: int) -> tuple[int, int]:
    listed = data.STAGES[stage]["reward"]
    return listed["item_id"], listed["count"] * max(1, int(multiple or 1))


# Pays a cleared stage's coins and records the clear. Returns (item, count, coins earned in all).
def record_clear(account_id: str, stage: int, multiple: int) -> tuple[int, int, int]:
    item, count = reward(stage, multiple)
    state_store.add_res_amount(account_id, item, count)
    state_store.mark_version_episode_pass(account_id, stage)
    return item, count, state_store.add_version_episode_lifetime_coin(account_id, count)


# (progress, complete) for one event task, from the saved stage clears and coin total.
def _progress(saved: dict, task: dict) -> tuple[int, bool]:
    if task["kind"] == data.CLEAR_STAGE_GOAL:
        cleared = bool((saved["episodes"].get(str(task["point_id"])) or {}).get("is_pass"))
        return (1 if cleared else 0), cleared
    coins = saved["lifetime_coin_earned"]
    return coins, coins >= task["threshold"]


# Every event task as the game's task list shows it.
def entries(account_id: str) -> list:
    if not data.TASKS or not account_id:
        return []
    saved = state_store.get_version_episode_state(account_id)
    claimed = state_store.get_version_episode_tasks_claimed(account_id)
    listed = []
    for task_id, task in data.TASKS.items():
        done, complete = _progress(saved, task)
        listed.append(task_states.entry(task_id, task_id in claimed, complete, done))
    return listed


# Claims the requested event tasks that are complete. Returns ({item: count}, claimed ids).
def claim(account_id: str, task_ids: list) -> tuple[dict, list]:
    if not account_id or not data.TASKS:
        return {}, []
    saved = state_store.get_version_episode_state(account_id)

    # A task's reward if it is complete.
    def reward_of(task_id: int) -> Optional[list]:
        task = data.TASKS.get(task_id)
        return task.get("items", []) if task and _progress(saved, task)[1] else None

    return event_tasks.claim_listed(
        task_ids, state_store.get_version_episode_tasks_claimed(account_id), reward_of,
        lambda item, count: event_tasks.add_to_account(state_store, account_id, item, count),
        lambda task_id: state_store.mark_version_episode_task_claimed(account_id, task_id))
