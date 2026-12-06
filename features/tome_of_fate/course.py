# Tome of Fate Course nodes, weekly tasks and album: what is open, task progress and claims.

from typing import Optional

import clock
import state_store
from core import event_tasks, task_states
from features.battle_pass import rules as battle_pass
from features.tome_of_fate import course_data as data


# Starts a new week of weekly tasks if one began since the last check. Returns the week if progress was reset.
def reset_week(account_id: str) -> Optional[int]:
    if not account_id:
        return None
    week = battle_pass.week_index(int(clock.time()))
    return week if state_store.apply_curse_week_reset(account_id, week) else None


# (progress, complete) for one weekly task, from this week's counts.
def weekly_progress(account_id: str, task: dict) -> tuple[int, bool]:
    counts = state_store.get_curse_week_progress(account_id) if account_id else {}
    done = int(counts.get(task["kind"], 0))
    return done, done >= task["threshold"]


# How many entries of one album section are collected.
def album_count(account_id: str, section: int) -> int:
    return len(state_store.get_curse_illustrated(account_id).get(int(section), []))


# Every Course node as a task: its progress is the Seer level, and it is complete once that reaches the node's.
def course_entries(account_id: str, seer_level: int) -> list:
    claimed = state_store.get_curse_course_claimed(account_id)
    return [task_states.entry(node_id, node_id in claimed, seer_level >= node["level_required"], seer_level)
            for node_id, node in data.NODES.items()]


# Every weekly task as the game's task list shows it. The caller resets the week first.
def weekly_entries(account_id: str) -> list:
    claimed = state_store.get_curse_week_tasks_claimed(account_id)
    listed = []
    for task_id, task in data.WEEKLY_TASKS.items():
        done, complete = weekly_progress(account_id, task)
        listed.append(task_states.entry(task_id, task_id in claimed, complete, done))
    return listed


# Every album task as the game's task list shows it.
def album_entries(account_id: str) -> list:
    claimed = state_store.get_curse_illustrated_tasks_claimed(account_id)
    counts = {section: album_count(account_id, section) for section in data.ALBUM_TYPES}
    return [task_states.entry(task_id, task_id in claimed, counts[task["type"]] >= task["threshold"],
                              counts[task["type"]])
            for task_id, task in data.ALBUM_TASKS.items()]


# Adds a task reward item to the account.
def _add_item(account_id: str):
    return lambda item, count: event_tasks.add_to_account(state_store, account_id, item, count)


# Claims the Course nodes the Seer level has reached. `seer_level` is a function, asked once per node.
def claim_nodes(account_id: str, task_ids: list, seer_level) -> tuple[dict, list]:
    # A node's reward once the Seer level reaches it.
    def reward_of(task_id: int) -> Optional[list]:
        node = data.NODES.get(task_id)
        if not node or seer_level() < node["level_required"]:
            return None
        return [(item, count) for item, count, _limit in data.NODE_REWARD]

    return event_tasks.claim_listed(
        task_ids, state_store.get_curse_course_claimed(account_id), reward_of, _add_item(account_id),
        lambda task_id: state_store.mark_curse_course_claimed(account_id, task_id))


# Claims weekly tasks this week's counts reach. The caller resets the week first.
def claim_weekly(account_id: str, task_ids: list) -> tuple[dict, list]:
    # A weekly task's reward if this week's count reaches it.
    def reward_of(task_id: int) -> Optional[list]:
        task = data.WEEKLY_TASKS.get(task_id)
        return task.get("items", []) if task and weekly_progress(account_id, task)[1] else None

    return event_tasks.claim_listed(
        task_ids, state_store.get_curse_week_tasks_claimed(account_id), reward_of, _add_item(account_id),
        lambda task_id: state_store.mark_curse_week_task_claimed(account_id, task_id))


# Claims album tasks with enough entries collected.
def claim_album(account_id: str, task_ids: list) -> tuple[dict, list]:
    # An album task's reward once enough entries are collected.
    def reward_of(task_id: int) -> Optional[list]:
        task = data.ALBUM_TASKS.get(task_id)
        met = task and album_count(account_id, task["type"]) >= task["threshold"]
        return data.ALBUM_TASK_REWARD if met else None

    return event_tasks.claim_listed(
        task_ids, state_store.get_curse_illustrated_tasks_claimed(account_id), reward_of, _add_item(account_id),
        lambda task_id: state_store.mark_curse_illustrated_task_claimed(account_id, task_id))


# The open Course chapters, each with its open nodes and the unlock conditions already met.
# A node or chapter opens once the node it waits for is claimed.
def chapters(account_id: str) -> list:
    claimed = state_store.get_curse_course_claimed(account_id)
    open_nodes = {node_id for node_id, node in data.NODES.items()
                  if node["unlock_after_task_id"] is None or node["unlock_after_task_id"] in claimed}
    met = {node["unlock_condition_id"] for node in data.NODES.values()
           if node["unlock_condition_id"] is not None and node["unlock_after_task_id"] in claimed}
    listed = []
    for chapter in data.CHAPTERS:
        if chapter["unlock_after_task_id"] is not None and chapter["unlock_after_task_id"] not in claimed:
            continue
        own = {node_id: node for node_id, node in data.NODES.items() if node["chapter_id"] == chapter["id"]}
        listed.append({"chapter_id": chapter["id"], "node_list": [n for n in own if n in open_nodes],
                       "condition_list": [node["unlock_condition_id"] for node in own.values()
                                          if node["unlock_condition_id"] is not None
                                          and node["unlock_condition_id"] in met]})
    return listed


# Each album section with the entries collected.
def album(account_id: str) -> list:
    collected = state_store.get_curse_illustrated(account_id)
    return [{"type": category["type"], "id_list": collected.get(category["type"], [])}
            for category in data.ALBUM_CATEGORIES]
