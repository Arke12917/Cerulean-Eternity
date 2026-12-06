# How far each new player task is, claiming tasks, and claiming phase rewards.

from typing import Callable, NamedTuple, Optional

import state_store
from core import event_tasks, item_ids, task_states
from features.new_player_tasks import data
from features.multiverse import rules as multiverse_rules
from features.retrieval import rules as retrieval_rules


# What other systems know about the player's stages.
class StageRecords(NamedTuple):
    hard_stage_stars: Callable    # (stage) -> stars on a hard story stage, or None if it is not one
    tutorial_floors: dict         # tutorial stage -> how many floors it has
    linear_stages: dict           # stage -> its Head Librarian ("linear") stage details
    material_stages: dict         # stage -> its material stage id
    log: Callable                 # writes a line to the server log


# (progress, passed) for a "pass this stage" goal, trying each kind of stage that keeps its own record.
def _stage_passed(account_id: str, stage: int, records: StageRecords) -> tuple[int, bool]:
    hard_stages = state_store.get_hardmode(account_id).get("points") or {}
    if str(stage) in hard_stages:
        cleared = int((hard_stages[str(stage)] or {}).get("clears", 0)) > 0
        return (1 if cleared else 0), cleared
    if state_store.get_curse_run_result(account_id, stage):
        return 1, True
    if stage == data.TUTORIAL_STAGE:
        floors = int(state_store.get_buddy_teach_progress(account_id).get(str(stage), 0))
        return floors, floors >= records.tutorial_floors[stage]
    if stage in records.linear_stages:
        linear_id = records.linear_stages[stage]["linear_id"]
        passed = bool((state_store.get_linear_progress(account_id).get(str(linear_id)) or {}).get("passed"))
        return (1 if passed else 0), passed
    if stage in records.material_stages:
        stars = state_store.get_material_point_stars(account_id, records.material_stages[stage])
        return len(stars), len(stars) > 0
    return 0, False


# (progress, complete) for a goal type; the caller handles errors. Unknown types are never complete.
def _measure(account_id: str, goal: int, target: int, settings: list, records: StageRecords) -> tuple[int, bool]:
    if goal == data.STORY_STAGE_CLEARED:
        done = settings[0] in state_store.get_finished_node_ids(account_id)
        return (1 if done else 0), done
    if goal == data.DRAWS:
        count = retrieval_rules.total_draws(retrieval_rules.load(account_id))
    elif goal == data.BUILDING_LEVEL:    # settings: [building type]
        count = state_store.get_building_levels(account_id).get(settings[0], 0)
    elif goal == data.ITEM_SPENT:    # settings: [item]
        count = state_store.get_res_spent(account_id, settings[0])
    elif goal == data.PERIPHERAL_STARS:    # settings: [stage, stars needed]
        stars = len(multiverse_rules.fixed_stars(multiverse_rules.load(account_id), settings[0]))
        return min(stars, settings[1]), stars >= settings[1]
    elif goal == data.SKILL_UPGRADES:    # settings: [upgrades each character needs]; the target counts the characters
        count = sum(1 for upgrades in state_store.get_skill_upgrades_by_buddy(account_id).values() if upgrades >= settings[0])
    elif goal == data.MARK_UPGRADES:
        count = state_store.get_puzzle_upgrade_count(account_id)
    elif goal == data.STAGE_STARS:
        count = records.hard_stage_stars(settings[0]) or 0
    elif goal == data.ENDLESS_SCORE:
        count = int((state_store.get_infinite_scores(account_id).get(str(settings[0])) or {}).get("score", 0))
    elif goal == data.BOSS_PASSED:
        passed = str(settings[0]) in state_store.get_boss_fight_pass_times(account_id)
        return (1 if passed else 0), passed
    elif goal == data.AFFECTION_LEVEL:
        count = max([state_store.get_buddy_favor(account_id, character)["favor_lv"]
                     for character in state_store.list_owned_buddy_ids(account_id)] + [0])
    elif goal == data.CHARACTERS_AT_LEVEL:    # settings: [unused, level]
        count = sum(1 for character in state_store.list_owned_buddy_ids(account_id)
                    if state_store.get_buddy_progress(account_id, character)["lv"] >= settings[1])
    elif goal == data.WEAPONS_AT_LEVEL:    # settings: [unused, level]
        level = settings[1]
        count = sum(1 for weapon in state_store.list_instances(account_id).values() if weapon["lv"] >= level)
    elif goal == data.STAGE_PASSED and settings:
        return _stage_passed(account_id, settings[0], records)
    else:
        return 0, False
    return count, count >= target


# (progress, complete) for one task. Tasks the server cannot follow, and errors, count as not started.
def progress(account_id: str, task: dict, records: StageRecords) -> tuple[int, bool]:
    if not task.get("trackable") or not account_id:
        return 0, False
    goal, target, settings = task["type"], task["value"], task.get("params") or []
    try:
        return _measure(account_id, goal, target, settings, records)
    except Exception as error:
        records.log(f"[gate] could not check new player task {task.get('id')}: {error}")
    return 0, False


# Every new player task as the game's task list shows it.
def entries(account_id: str, records: StageRecords) -> list:
    claimed = set(state_store.get_newbie_tasks_claimed(account_id) if account_id else [])
    listed = []
    for task in data.TASKS:
        done, complete = progress(account_id, task, records)
        listed.append(task_states.entry(task["id"], task["id"] in claimed, complete, done))
    return listed


# Claims the requested tasks that are complete. Returns ({item: count}, claimed ids).
def claim(account_id: str, task_ids: list, records: StageRecords) -> tuple[dict, list]:
    if not account_id:
        return {}, []
    by_id = {task["id"]: task for task in data.TASKS}

    # A task's reward if it is complete; a complete task missing from the reward table is logged and stays unclaimed.
    def reward_of(task_id: int) -> Optional[list]:
        if task_id not in by_id or not progress(account_id, by_id[task_id], records)[1]:
            return None
        reward = data.TASK_REWARDS.get(str(task_id))
        if not reward:
            records.log(f"[gate] task_submit: no award data for newbie task {task_id}")
            return None
        return reward.get("items", [])

    return event_tasks.claim_listed(
        task_ids, set(state_store.get_newbie_tasks_claimed(account_id)), reward_of,
        lambda item, count: item_ids.add_screen_reward(state_store, account_id, item, count),
        lambda task_id: state_store.mark_newbie_task_claimed(account_id, task_id))


# The phase whose reward can be claimed next: the first unclaimed one. Phases are claimed in order.
def next_phase(account_id: str) -> Optional[int]:
    claimed = set(state_store.get_newbie_task_groups_claimed(account_id))
    return next((phase for phase in data.PHASES if phase not in claimed), None)


# The phases the game shows: the claimed ones and the one being worked on.
def phase_states(account_id: str) -> list:
    claimed = set(state_store.get_newbie_task_groups_claimed(account_id))
    shown = []
    for phase in data.PHASES:
        shown.append({"id": phase, "state": data.PHASE_CLAIMED if phase in claimed else data.PHASE_OPEN})
        if phase not in claimed:
            break
    return shown


# Adds a phase's reward to the bag, leaving out items the table marks as not bag items.
# Returns [(item, count, new total)], or None when the table has no reward for the phase.
def grant_phase_reward(account_id: str, phase: int) -> Optional[list]:
    reward = data.PHASE_REWARDS.get(str(phase))
    if not reward:
        return None
    skipped = set(reward.get("non_bag_items") or [])    # these are given nowhere (on the list of unused things)
    given = [(item, count) for item, count in reward.get("items", []) if item not in skipped]
    for item, count in given:
        item_ids.add_screen_reward(state_store, account_id, item, count)
    return given
