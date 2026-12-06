# The day's targets, what a shot costs and hits, and the event's tasks.

import os
import random
from typing import Optional

import gamedata
from core import task_states


# The event's tables from the game's data; empty (with a warning) if the file cannot be read.
def _load() -> dict:
    path = os.path.join(gamedata.DATA_DIR, "shooting_game.json")
    try:
        return gamedata.read_json(path)
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; the shooting game will be inert")
        return {}


# The whole event table: activity id, shot costs, bonus item, the day's targets and the tasks.
CONFIG = _load()

# The kinds of shot in the game's shot message (its SHOOT_TYPE list).
# Any other number is treated like a random shot, but without the bonus item.
RANDOM_SHOT = 0    # hits a random target left, and also gives the bonus item
AIMED_SHOT = 1     # hits the chosen target


# A fresh board: every target of the day, numbered from 1 and not yet hit.
def new_targets() -> list:
    return [{"index": number, "type": target["type"], "quality": target["quality"], "award_id": target["award_id"],
             "is_invalid": False,    # the game's word for "already hit"
             "items": target.get("items", [])}
            for number, target in enumerate(CONFIG.get("targets", []), 1)]


# A target as the game receives it: without its prize items.
def target_view(target: dict) -> dict:
    return {key: target[key] for key in ("index", "type", "quality", "award_id", "is_invalid")}


# (item id, count) one shot of this kind costs.
def shot_cost(kind: int) -> tuple[int, int]:
    if kind == AIMED_SHOT:
        return CONFIG["accurate_consume_id"], CONFIG["accurate_consume_count"]
    return CONFIG["consume_id"], CONFIG["consume_count"]


# The target a shot hits: the aimed one if it is still there, else a random one left. None if there is none.
# `rng` is a parameter so tests can choose the target.
def hit_by(targets: list, kind: int, aimed_index: Optional[int], rng=random) -> Optional[dict]:
    if kind == AIMED_SHOT:
        return next((target for target in targets if target["index"] == aimed_index and not target["is_invalid"]), None)
    left = [target for target in targets if not target["is_invalid"]]
    return rng.choice(left) if left else None


# The names of the two counts the event's counter tasks read, as the data file spells them.
CLARITY_COUNTER = "clarity"          # Clarity spent on stages (the game's condition type 1027 for item 4)
COMMISSION_COUNTER = "commissions"   # building commissions completed (condition type 1150, "Babel Tower field missions")


# The event's tasks that count something: Clarity spent or commissions done.
def counter_tasks() -> list:
    return CONFIG.get("counter_tasks", [])


# One counter task as the game's task list shows it: its progress is capped at what it needs.
# It is claimable once the count reaches the target, and shows claimed once `claimed`.
def counter_entry(task: dict, count: int, claimed: bool) -> dict:
    done = count >= task["value"]
    state = task_states.CLAIMED if claimed else task_states.CLAIMABLE if done else task_states.IN_PROGRESS
    return {"id": task["id"], "state": state, "progress": [{"id": task["condition_id"], "progress": min(count, task["value"])}]}


# The counter tasks `task_ids` asks for that are complete and not claimed yet; each is listed once, in the data's order.
def claimable_counter_tasks(task_ids: list, counts: dict, claimed: set) -> list:
    return [task for task in counter_tasks()
            if task["id"] in task_ids and task["id"] not in claimed and counts.get(task["counter"], 0) >= task["value"]]


# The counter tasks that `counter` going from `before` to `after` completes.
def completed_by(counter: str, before: int, after: int) -> list:
    return [task for task in counter_tasks() if task["counter"] == counter and before < task["value"] <= after]


# The event's tasks as the game's task list shows them. The daily login task is left out when not logged in.
# It is claimable once a day: it shows claimed when `claimed_day` is `today`.
# `counts` are the saved counts of Clarity spent and commissions done, and `claimed` the counter tasks already claimed.
# (These tasks used to stay at zero because nothing counted them.)
def task_entries(claimed_day: Optional[int], today: int, logged_in: bool, counts: Optional[dict] = None,
                 claimed: Optional[set] = None) -> list:
    entries = []
    login = CONFIG.get("daily_login_task")
    if login and logged_in:
        state = task_states.CLAIMED if claimed_day == today else task_states.CLAIMABLE
        entries.append({"id": login["id"], "state": state,
                        "progress": [{"id": login["condition_id"], "progress": login["condition_value"]}]})
    for task in counter_tasks():
        entries.append(counter_entry(task, (counts or {}).get(task["counter"], 0), task["id"] in (claimed or set())))
    return entries
