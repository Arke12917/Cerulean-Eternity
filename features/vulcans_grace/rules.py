# Vulcan's Grace: which tasks count as done and when a weapon may be picked.

import os
from typing import Optional

import gamedata
from core import task_states

# The kinds of task the event has, as the game's condition types, with what each one reads.
LEVEL_TASK = 1008          # reach a Seer level
DRAW_TASK = 1066           # make a number of Retrieval draws
NODE_TASK = 1083           # finish a story node (param: its id)
ITEM_HISTORY_TASK = 1121   # earn a total of an item (param: its id)
FISH_STARS_TASK = 1187     # earn a star in a fishing stage (params: activity, stage)
SCORE_TASK = 1189          # reach a total score in the stall event (param: activity)
PONDER_TASK = 1190         # pass a Time and Thoughts stage (params: activity, stage)


# The event table: the activity id, its tasks, how many must be done and the weapons to choose from.
# It is empty, with a warning, if the file cannot be read.
def _load() -> dict:
    path = os.path.join(gamedata.DATA_DIR, "vulcans_grace.json")
    try:
        return gamedata.read_json(path)
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; Vulcan's Grace's screen will stay inert (nil activity data)")
        return {}


# The whole event table.
CONFIG = _load()


# How far one task is, by the facts about the account the gate collects: the figure the game shows as "(done/target)".
# The facts are "level", "draws" and "score" (the stall event's total).
# Then "item_history" (item id -> total earned) and "nodes" (finished node ids).
# Last "fish_stars" (stage -> stars earned) and "passed" (Time and Thoughts stages passed).
# A task of a finished node or passed stage is 1 of 1, so a task that is not met reads 0.
def task_value(task: dict, facts: dict) -> int:
    kind, param = task["type"], task["param"]
    if kind == LEVEL_TASK:
        return facts["level"]
    if kind == DRAW_TASK:
        return facts["draws"]
    if kind == NODE_TASK:
        return 1 if param[0] in facts["nodes"] else 0
    if kind == ITEM_HISTORY_TASK:
        return facts["item_history"].get(param[0], 0)
    if kind == FISH_STARS_TASK:
        return facts["fish_stars"].get(param[1], 0)
    if kind == SCORE_TASK:
        return facts["score"]
    return 1 if kind == PONDER_TASK and param[1] in facts["passed"] else 0


# Whether one task is done, by the facts about the account the gate collects.
def task_done(task: dict, facts: dict) -> bool:
    return task_value(task, facts) >= task["target"]


# The event's tasks as the game's task list shows them: each with its figure, up to its target, and done ones as finished.
# The tasks pay nothing of their own, so a done one is sent as already taken, which keeps a claim button and a red dot away.
# The game reads the figures and the done count from this list, so without it every task showed 0/0 whatever the player had done.
def task_entries(facts: dict) -> list:
    entries = []
    for task in CONFIG.get("tasks", []):
        done = task_done(task, facts)
        entries.append(task_states.entry(task["id"], done, done, min(task_value(task, facts), task["target"])))
    return entries


# How many of its tasks are done by the account's `facts`.
def completed_tasks(facts: dict) -> int:
    return sum(1 for task in CONFIG.get("tasks", []) if task_done(task, facts))


# Why this claim is refused apart from the weapon itself, or None.
# `claimed` lists the claimed picks, and `facts` are the account's facts for the tasks. The checks run in this order.
def refusal(activity_id, index, claimed: list, facts: dict) -> Optional[str]:
    if index in claimed:
        return f"index={index} already claimed"
    done = completed_tasks(facts)
    if done < CONFIG["task_count_threshold"]:
        return f"complete_task_cnt={done} < {CONFIG['task_count_threshold']}"
    return None
