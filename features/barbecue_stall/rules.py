# The stall's stages, upgrades and tasks. `state` below is the account's saved stall progress.

import os
from typing import Callable, Optional

import gamedata
import state_store
from core import event_tasks, task_states

# The activity number the game puts in the stall's messages.
ACTIVITY_ID = 36
# The group the game's task table puts the stall tasks in, used if the task file cannot be read. Nothing reads it.
DEFAULT_TASK_GROUP_ID = 333
# The level every stall station starts at, as the game assumes for a station it has not heard of.
FIRST_STATION_LEVEL = 1
# The kind of task that asks for a stage to be cleared; the other kind asks for a total score over all games.
CLEAR_STAGE_TASK = "clear_episode"


# `build` applied to data file `file_name`, or `empty` with a warning saying what stops working (`effect`).
def _load(file_name: str, effect: str, build: Callable, empty):
    path = os.path.join(gamedata.DATA_DIR, file_name)
    try:
        return build(gamedata.read_json(path))
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; {effect}")
        return empty


# The game's stages by id; each may require the stage before it. Stage 999 is the tutorial, which the game never scores.
STAGES = _load("barbecue_stall_episodes.json", "Summer Feast Stall will show no stages",
               lambda data: {int(stage["id"]): stage for stage in data["episodes"]}, {})
# Station upgrades by id: the station, the level it needs, the level it gives and its cost.
UPGRADES = _load("barbecue_stall_upgrades.json", "stall upgrades will be unavailable",
                 lambda data: {int(upgrade["id"]): upgrade for upgrade in data["upgrades"]}, {})
# (task group, tasks by id) from the game's task table.
TASK_GROUP_ID, TASKS = _load("barbecue_stall_tasks.json", "stall tasks will be unavailable",
                             lambda data: (data["group_id"], {int(task["id"]): task for task in data["tasks"]}),
                             (DEFAULT_TASK_GROUP_ID, {}))


# The best score of a stage.
def _best(state: dict, stage_id: int) -> int:
    return int(state["episodes"].get(str(stage_id), 0))


# One stage as the game receives it: its best score, and whether the stage before it was scored.
def stage_entry(state: dict, stage_id: int, stage: dict) -> dict:
    previous = stage.get("front_episode_id") or 0
    can_play = _best(state, previous) > 0 if previous else True
    return {"episode_id": stage_id, "score": _best(state, stage_id), "is_challenge": can_play, "is_lock": False}


# Every stage, by id.
def stage_list(state: dict) -> list:
    return [stage_entry(state, stage_id, stage) for stage_id, stage in sorted(STAGES.items())]


# A station's current level.
def station_level(state: dict, station_id: int) -> int:
    return int(state["sys_lv"].get(str(station_id), FIRST_STATION_LEVEL))


# Every station that can be upgraded, with its level.
def station_list(state: dict) -> list:
    stations = sorted({upgrade["sys_id"] for upgrade in UPGRADES.values()})
    return [{"id": station, "lv": station_level(state, station)} for station in stations]


# Why this upgrade cannot be bought now, apart from its cost, or None.
def upgrade_refusal(state: dict, upgrade_id: int, upgrade: dict) -> Optional[str]:
    done = upgrade_id in {int(i) for i in state["finished_sys_task_ids"]}
    level = station_level(state, upgrade["sys_id"])
    if done or level != upgrade["limitation_lv"]:
        return f"already={done} cur_lv={level} needs={upgrade['limitation_lv']}"
    return None


# (whether a task is complete, its progress): a cleared stage counts 1; score tasks show the total score.
def task_progress(state: dict, task: dict) -> tuple[bool, int]:
    if task["kind"] == CLEAR_STAGE_TASK:
        complete = _best(state, task["episode_id"]) > 0
        return complete, 1 if complete else 0
    return state["lifetime_score"] >= task["threshold"], state["lifetime_score"]


# Every task as the game's task list shows it; `claimed` holds the claimed ids. Progress is not capped at the target.
def task_entries(state: dict, claimed: set) -> list:
    entries = []
    for task_id, task in TASKS.items():
        complete, progress = task_progress(state, task)
        if task_id in claimed:
            task_state = task_states.CLAIMED
        else:
            task_state = task_states.CLAIMABLE if complete else task_states.IN_PROGRESS
        entries.append({"id": task_id, "state": task_state, "progress": [{"id": task_id, "progress": progress}]})
    return entries


# Claims the complete, unclaimed tasks among `task_ids`; rewards go through `add_item(item id, count)`.
# Returns ({item id: total}, claimed ids). A task listed twice is paid once.
def claim_tasks(account_id: str, task_ids: list, add_item: Callable[[int, int], None]) -> tuple[dict, list]:
    state = state_store.get_barbecue_state(account_id)

    # The reward of a complete task, else None.
    def reward_of(task_id: int) -> Optional[list]:
        task = TASKS.get(task_id)
        return task.get("items", []) if task and task_progress(state, task)[0] else None

    return event_tasks.claim_listed(task_ids, state_store.get_barbecue_tasks_claimed(account_id), reward_of, add_item,
                                    lambda task_id: state_store.mark_barbecue_task_claimed(account_id, task_id))
