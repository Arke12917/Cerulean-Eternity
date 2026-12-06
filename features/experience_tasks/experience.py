# Experience tasks on the quest screen.

from typing import Optional
import os

import state_store
import gamedata

# The experience task tables, taken from the game's own config.
_PATH = os.path.join(gamedata.DATA_DIR, "experience_tasks.json")
# The experience tasks, their stages and the dispatch missions that unlock them.
DATA = gamedata.read_json(_PATH)

# Task id -> the task: its group, its conditions and its award.
TASKS = {t["id"]: t for t in DATA["tasks"]}
# Episode id -> the independent stage that a task asks the player to clear.
POINTS = {p["epi_id"]: p for p in DATA["points"]}
# Group id -> the task of that group; every task is its own group.
GROUP_TASK = {t["group"]: t["id"] for t in DATA["tasks"]}
# Dispatch task id -> its group and the conditions for it to be offered.
BIRDS = {b["task_id"]: b for b in DATA["birds"]}
# The condition types of a dispatch mission: a story node is finished, a group is finished and a buddy event is finished.
COND_NODE_FINISHED, COND_GROUP_FINISHED, COND_BUDDY_EVENT_FINISHED = 1083, 1091, 1092
# The game's challenge type of the independent stages that these tasks use.
CHALLENGE_TYPE = 14
# The states of a task: in progress, complete and ready to claim, and received; they are the game's own states 2, 3 and 4.
ACCEPT, COMPLETE, GOT_AWARD = 2, 3, 4


# The route of each stage by its episode id: the tower, floor and room it is fought in; the stages have no stars.
def routes() -> dict:
    return {p["epi_id"]: dict(tower_id=p["tower_id"], floor_id=p["floor_id"], room_num=p["room_num"], room_id=p["room_id"], cur_tp_dir=0,
                              star_conditions=[], scene_logic=p["scene_logic"]) for p in DATA["points"]}


# The experience record of the account, with the passed, claimed and unlocked task lists there.
def load(account_id: str) -> dict:
    s = state_store.get_experience(account_id)
    s.setdefault("passed", [])
    s.setdefault("claimed", [])
    s.setdefault("unlocked", [])
    return s


# Stores the experience record `s` of the account.
def save(account_id: str, s: dict) -> None:
    state_store.set_experience(account_id, s)


# Whether the stage that the condition `cond` names was passed.
def _done(s: dict, cond: dict) -> bool:
    return cond["epi"] in s["passed"]


# The state of the task `task`: received when claimed, complete when all its stages were passed, else in progress.
def state_of(s: dict, task: dict) -> int:
    if task["id"] in s["claimed"]:
        return GOT_AWARD
    return COMPLETE if all(_done(s, c) for c in task["conditions"]) else ACCEPT


# The task `task` in the form the game lists it, with the progress of each of its conditions.
def entry(s: dict, task: dict) -> dict:
    return {"event_id": task["id"], "task_id": task["id"], "state": state_of(s, task), "buddy_event_id": 0, "mascot_event_id": 0,
            "progress": [{"id": c["id"], "progress": c["value"] if _done(s, c) else 0} for c in task["conditions"]]}


# The tasks that are unlocked and not yet claimed, in the form the game lists them.
def entries(s: dict) -> list:
    return [entry(s, t) for t in DATA["tasks"] if t["id"] in s["unlocked"] and t["id"] not in s["claimed"]]


# Unlocks the task of the group `group`; returns its id, or None when there is none or it was unlocked.
def unlock_group(s, group):
    tid = GROUP_TASK.get(int(group))
    if tid is None or tid in s["unlocked"]:
        return None
    s["unlocked"].append(tid)
    return tid


# Whether the task of the group `group` is unlocked and complete.
def group_finished(s: dict, group: int) -> bool:
    tid = GROUP_TASK.get(int(group))
    return tid is not None and tid in s["unlocked"] and state_of(s, TASKS[tid]) >= COMPLETE


# The dispatch mission to offer next, or None when there is none.
# It is the first one, by group, whose task is not unlocked and whose conditions hold for `finished_nodes` and `s`.
def next_bird_task(s: dict, finished_nodes: set) -> Optional[int]:
    for b in sorted(DATA["birds"], key=lambda x: x["group"]):
        if GROUP_TASK.get(b["group"]) in s["unlocked"]:
            continue
        ok = True
        for c in b["conditions"]:
            if c["type"] == COND_NODE_FINISHED:
                ok = ok and c["param"] in finished_nodes
            elif c["type"] == COND_GROUP_FINISHED:
                ok = ok and group_finished(s, c["param"])
            else:
                ok = False
        if ok:
            return b["task_id"]
    return None


# Records that the stage `epi_id` was passed; returns the unlocked tasks that it may have completed.
def record_pass(s: dict, epi_id: int) -> list:
    if epi_id not in s["passed"]:
        s["passed"].append(epi_id)
    return [t["id"] for t in DATA["tasks"] if any(c["epi"] == epi_id for c in t["conditions"]) and t["id"] in s["unlocked"] and t["id"] not in s["claimed"]]


# Claims the task `task_id`, giving (0, the award items) when it is unlocked and complete.
# Gives (1, an empty list) otherwise.
def claim(s: dict, task_id: int) -> tuple:
    task = TASKS.get(task_id)
    if task is None or task_id not in s["unlocked"] or state_of(s, task) != COMPLETE:
        return 1, []
    s["claimed"].append(task_id)
    return 0, [tuple(x) for x in task["award_items"]]
