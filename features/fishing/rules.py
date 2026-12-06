# The fishing stages and their tasks. `episodes` below is the account's saved result per stage id.

import os
from typing import Callable, Optional

import gamedata
import state_store
from core import event_tasks, task_states

# How many stars a stage has; one star or more passes it.
STARS_PER_STAGE = 3
# The task kind that asks for a stage to be passed; the other kind asks for stages with all stars.
PASS_STAGE_TASK = "clear_stage"


# Loads (event table, stages by id, task rewards by task id) from the game's data.
# A failure empties the event table, so the event stays inert; what was read before the failure is kept.
def _load() -> tuple[dict, dict, dict]:
    config, stages, tasks = {}, {}, {}
    try:
        config = (gamedata.read_json(os.path.join(gamedata.DATA_DIR, "fish_game.json")) or {}).get("35") or {}
        stage_table = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "fish_game_stage.json")) or {}
        for stage in stage_table.get("stages", []):
            stages[int(stage["id"])] = stage
        awards = (gamedata.read_json(os.path.join(gamedata.DATA_DIR, "fish_game_task_awards.json")) or {}).get("tasks") or {}
        tasks = {int(task_id): award for task_id, award in awards.items()}
        print(f"[gate] STARTUP: loaded Fishing Under the Stars -- {len(stages)} stage(s), {len(tasks)} task(s)")
    except Exception as error:
        config = {}
        print(f"[gate] WARNING: could not load fish_game*.json: {error}; the fishing event will be inert")
    return config, stages, tasks


# The event table (activity 35 in the game's file), the stages by id and each task's reward and goal.
CONFIG, STAGES, TASKS = _load()


# One stage as the game receives it, with the saved best score and stars.
def stage_entry(stage_id: int, result: dict) -> dict:
    return {"episode_id": stage_id, "score": result.get("score", 0), "star_map": result.get("star_map") or [],
            "is_pass": bool(result.get("is_pass"))}


# Every stage, by id.
def stage_list(episodes: dict) -> list:
    return [stage_entry(stage_id, episodes.get(stage_id) or {}) for stage_id in sorted(STAGES)]


# (whether a task is complete, its progress): a passed stage counts 1; the other tasks count fully starred stages.
def task_progress(task: dict, episodes: dict) -> tuple[bool, int]:
    if task.get("kind") == PASS_STAGE_TASK:
        passed = bool((episodes.get(task["stage_id"]) or {}).get("is_pass"))
        return passed, 1 if passed else 0
    full = sum(1 for result in episodes.values() if len(result.get("star_map") or []) >= STARS_PER_STAGE)
    return full >= task.get("star3_count", 0), full


# Every task as the game's task list shows it; `claimed` holds claimed ids. Progress is not capped.
def task_entries(episodes: dict, claimed: set) -> list:
    entries = []
    for task_id, task in TASKS.items():
        complete, progress = task_progress(task, episodes)
        if task_id in claimed:
            task_state = task_states.CLAIMED
        else:
            task_state = task_states.CLAIMABLE if complete else task_states.IN_PROGRESS
        entries.append({"id": task_id, "state": task_state, "progress": [{"id": task_id, "progress": progress}]})
    return entries


# Claims complete tasks among `task_ids`. A task listed twice is paid once.
def claim_tasks(account_id: str, task_ids: list, add_item: Callable[[int, int], None]) -> tuple[dict, list]:
    claimed_before = state_store.get_fish_game_tasks_claimed(account_id)
    episodes = state_store.get_fish_game_episodes(account_id)

    # The reward of a complete task, else None.
    def reward_of(task_id: int) -> Optional[list]:
        task = TASKS.get(task_id)
        return task.get("items", []) if task and task_progress(task, episodes)[0] else None

    return event_tasks.claim_listed(task_ids, claimed_before, reward_of, add_item,
                                    lambda task_id: state_store.mark_fish_game_task_claimed(account_id, task_id))
