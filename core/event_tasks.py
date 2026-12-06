# Tasks of events that keep their own progress: listing them, refreshing them and claiming their rewards.
# An event's rules module offers these. load(account) and save(account, state), where state["claimed"] lists claimed ids.
# TASKS: {task id: task with "cond_id", "value" and "items"}. task_progress(state, task) -> (progress, complete).

from typing import Callable, Iterable, Optional

from core import item_ids, task_states


# Every task of the given events as the game's task list shows it, with its state and progress capped at what it needs.
def entries(account_id: str, events: Iterable) -> list:
    listed = []
    for event in events:
        state = event.load(account_id)
        for task_id, task in event.TASKS.items():
            progress, complete = event.task_progress(state, task)
            if task_id in state["claimed"]:
                task_state = task_states.CLAIMED
            else:
                task_state = task_states.CLAIMABLE if complete else task_states.IN_PROGRESS
            listed.append({"id": task_id, "state": task_state,
                           "progress": [{"id": task["cond_id"], "progress": min(progress, task["value"])}]})
    return listed


# Resends the task list and shows each of these events' tasks that can now be claimed.
# `push_task_list` sends the list and returns it; `push_task_info` shows one task. Errors are the caller's to handle.
# `only` limits it to those task ids; no caller uses that (on the list of unused things).
def show_ready(events: Iterable, push_task_list: Callable[[], list], push_task_info: Callable, only: Optional[set] = None) -> None:
    ours = {task_id for event in events for task_id in event.TASKS}
    for entry in push_task_list():
        if entry["id"] in ours and entry["state"] == task_states.CLAIMABLE and (only is None or entry["id"] in only):
            push_task_info(entry)


# show_ready after an event action, with errors only logged, so that they cannot undo the action's answer.
def show_claimable(events: Iterable, push_task_list: Callable[[], list], push_task_info: Callable, log: Callable,
                   only: Optional[set] = None) -> None:
    try:
        show_ready(events, push_task_list, push_task_info, only)
    except Exception as error:
        log(f"[gate] event task refresh failed: {error}")


# Claims every requested task of these events that is complete and unclaimed, in the events' order.
# Rewards go through `add_item(item id, count)`. Returns ({item id: total count}, claimed task ids).
def claim(account_id: str, events: Iterable, task_ids: list, add_item: Callable[[int, int], None]) -> tuple[dict, list]:
    totals: dict[int, int] = {}
    claimed: list = []
    for event in events:
        state = event.load(account_id)
        claimed_here = False
        for task_id in task_ids:
            task = event.TASKS.get(task_id)
            if not task or task_id in state["claimed"] or not event.task_progress(state, task)[1]:
                continue
            for item_id, count in task["items"]:
                add_item(item_id, count)
                totals[item_id] = totals.get(item_id, 0) + count
            state["claimed"].append(task_id)
            claimed.append(task_id)
            claimed_here = True
        if claimed_here:
            event.save(account_id, state)
    return totals, claimed


# Claims tasks for events that keep their claimed ids apart from the rest of their progress.
# Each id in `task_ids` not in `claimed_before` is claimable when `reward_of(id)` gives its items (else None).
# The items are paid through `add_item`, and `mark(id)` records the claim.
# An id listed twice is paid once: each claim is also remembered for the rest of the loop.
def claim_listed(task_ids: list, claimed_before: set, reward_of: Callable[[int], Optional[list]],
                 add_item: Callable[[int, int], None], mark: Callable[[int], None]) -> tuple[dict, list]:
    totals: dict[int, int] = {}
    claimed: list = []
    done = set(claimed_before)
    for task_id in task_ids:
        if task_id in done:
            continue
        items = reward_of(task_id)
        if items is None:
            continue
        for item_id, count in items:
            add_item(item_id, count)
            totals[item_id] = totals.get(item_id, 0) + count
        mark(task_id)
        done.add(task_id)
        claimed.append(task_id)
    return totals, claimed


# Adds `count` of an item as currency or to the bag, as event rewards do. They skip the bag size check (on the list to fix).
# `store` is the account storage module.
def add_to_account(store, account_id: str, item_id: int, count: int) -> None:
    item_ids.add_screen_reward(store, account_id, item_id, count)
