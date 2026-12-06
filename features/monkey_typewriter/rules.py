# How the typewriter fills up over time, what the upgrades do, and the event's tasks.
# `state` below is the account's saved typewriter.

import os
from typing import Callable, Optional

import gamedata
import state_store
from core import event_tasks, task_states


# The event's tables from the game's data; empty (with a warning) if the file cannot be read.
def _load() -> dict:
    path = os.path.join(gamedata.DATA_DIR, "monkey_typer.json")
    try:
        return gamedata.read_json(path)
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; Monkey Typewriter's 'Start Analysis' will time out (network failed)")
        return {}


# The whole event table: activity id, coin item, questions, word milestones and upgrade levels.
CONFIG = _load()
# Questions by id: each needs a number of words, comes after "pre_id" and has a reward task.
QUESTIONS = {question["id"]: question for question in CONFIG.get("questions", [])}
# The same questions by their task id.
QUESTIONS_BY_TASK = {question["task_id"]: question for question in CONFIG.get("questions", [])}
# Total-word milestones by task id: each pays coins once enough words were ever typed.
MILESTONES = {milestone["task_id"]: milestone for milestone in CONFIG.get("progress_milestones", [])}

# The upgrade types, numbered as in the game's MONKEY_TYPEWRITER_UPGRADE_TYPE list. Each level's "value" means:
OVERHEAT_LIMIT = 1      # minutes the typewriter runs before overheating, until clicked
TYPEWRITER_SPEED = 2    # a speed bonus for the monkeys, in ten-thousandths
CLICK_WORDS = 3         # words one click types
MONKEY_COUNT = 4        # how many monkeys type
MONKEY_SPEED = 5        # words per minute for each monkey
# Type 6, coin output, has a single level in the table, so it is never upgraded or used here.
# The speed bonus is given in this fraction of a whole.
SPEED_BONUS_SCALE = 10000
# The level every upgrade starts at.
FIRST_LEVEL = 1
# Seconds in a minute, for the per-minute values.
SECONDS_PER_MINUTE = 60

# A question's state as saved; the game's own state numbers (MONKEY_TYPEWRITER_QUESTION_STATE) are below.
PARSING = "PARSING"              # being typed
COMPLETE = "COMPLETE"            # all words typed, reward not yet acknowledged
GAINED_AWARD = "GAINED_AWARD"    # finished; the next question may start
# What the game calls each state in the screen message.
STATE_NUMBERS = {PARSING: 1, COMPLETE: 2, GAINED_AWARD: 3}


# The table row of an upgrade at a level, clamped to the levels that exist; a zero row for an unknown upgrade.
def upgrade_row(upgrade_type: int, level: int) -> dict:
    rows = CONFIG.get("upgrades", {}).get(str(upgrade_type), [])
    if not rows:
        return {"level": level, "value": 0, "cost": 0}
    return rows[min(max(level, FIRST_LEVEL), len(rows)) - 1]


# The value of an upgrade at the player's level; `upgrades` is the saved {type (text): level}.
def upgrade_value(upgrades: dict, upgrade_type: int) -> float:
    return upgrade_row(upgrade_type, upgrades.get(str(upgrade_type), FIRST_LEVEL))["value"]


# Words typed per minute by all monkeys, as the game computes it.
def words_per_minute(upgrades: dict) -> float:
    bonus = upgrade_value(upgrades, TYPEWRITER_SPEED) / SPEED_BONUS_SCALE
    return upgrade_value(upgrades, MONKEY_COUNT) * upgrade_value(upgrades, MONKEY_SPEED) * (1 + bonus)


# Brings the typewriter up to time `now`: adds the words typed since the last update, until it overheats.
# Heat counts from the last click that cooled it. Changes `state` in place and returns it.
def tick(state: dict, now: int) -> dict:
    question = QUESTIONS.get(state["question_id"]) if state["question_state"] == PARSING else None
    if not question:
        state["baseline_time"] = now
        return state
    heat_limit = upgrade_value(state["upgrades"], OVERHEAT_LIMIT) * SECONDS_PER_MINUTE
    heat_used = max(0, state["baseline_time"] - state["overheat_start_time"])
    running = min(max(0, now - state["baseline_time"]), max(0, heat_limit - heat_used))
    typed = running / SECONDS_PER_MINUTE * words_per_minute(state["upgrades"])
    words = min(question["font_count"], state["banked_font"] + typed)
    state["lifetime_words"] += max(0, words - state["banked_font"])
    state["banked_font"] = words
    state["baseline_time"] = now
    if words >= question["font_count"]:
        state["question_state"] = COMPLETE
    return state


# One click: adds the click's words to the current question. Returns (words were added, the question just finished).
def type_by_click(state: dict) -> tuple[bool, bool]:
    if state["question_state"] != PARSING:
        return False, False
    question = QUESTIONS.get(state["question_id"])
    words = min(question["font_count"], state["banked_font"] + upgrade_value(state["upgrades"], CLICK_WORDS))
    added = max(0, words - state["banked_font"])
    state["lifetime_words"] += added
    state["banked_font"] = words
    if words < question["font_count"]:
        return added > 0, False
    state["question_state"] = COMPLETE
    return added > 0, True


# Whole minutes since the typewriter was last cooled by a click.
def minutes_running(state: dict, now: int) -> int:
    return int(max(0, now - state["overheat_start_time"]) // SECONDS_PER_MINUTE)


# Starting question `question_id` is allowed if it is the current one, the first one, or the next after a finished one.
# Returns (allowed, whether it is already running).
def can_start(state: dict, question_id: int) -> tuple[bool, bool]:
    question = QUESTIONS[question_id]
    running = state["question_id"] == question_id and state["question_state"] == PARSING
    first = question["pre_id"] is None and state["question_id"] is None
    next_one = state["question_id"] == question["pre_id"] and state["question_state"] == GAINED_AWARD
    return running or first or next_one, running


# Starts typing a new question at time `now`, with an empty page and a cooled typewriter.
def start_question(state: dict, question_id: int, now: int) -> None:
    state.update(question_id=question_id, question_state=PARSING, banked_font=0, baseline_time=now, overheat_start_time=now)


# Whether a question was finished: an earlier one than the current, or the current one fully typed.
def is_solved(state: dict, question_id: int) -> bool:
    current = state["question_id"]
    if current is None:
        return False
    if current > question_id:
        return True
    return current == question_id and state["question_state"] in (COMPLETE, GAINED_AWARD)


# One task as the game's task list shows it.
def _task_entry(task_id: int, claimed: set, complete: bool, progress: int) -> dict:
    if task_id in claimed:
        task_state = task_states.CLAIMED
    else:
        task_state = task_states.CLAIMABLE if complete else task_states.IN_PROGRESS
    return {"id": task_id, "state": task_state, "progress": [{"id": task_id, "progress": progress}]}


# Every question task and word milestone; milestone progress stops at the milestone.
def task_entries(state: dict, claimed: set) -> list:
    entries = []
    for question in CONFIG.get("questions", []):
        solved = is_solved(state, question["id"])
        entries.append(_task_entry(question["task_id"], claimed, solved, 1 if solved else 0))
    for milestone in CONFIG.get("progress_milestones", []):
        words = state["lifetime_words"]
        entries.append(_task_entry(milestone["task_id"], claimed, words >= milestone["words"], min(milestone["words"], int(words))))
    return entries


# Claims question and milestone tasks among `task_ids`, after bringing the typewriter up to `now`.
# The typewriter is saved even if nothing is claimed. A task listed twice is paid once.
def claim_tasks(account_id: str, task_ids: list, now: int, add_item: Callable[[int, int], None]) -> tuple[dict, list]:
    claimed_before = state_store.get_monkey_typer_tasks_claimed(account_id)
    state = tick(state_store.get_monkey_typer_state(account_id, CONFIG["activity_id"]), now)

    # The reward of a finished question or a reached milestone, else None.
    def reward_of(task_id: int) -> Optional[list]:
        question, milestone = QUESTIONS_BY_TASK.get(task_id), MILESTONES.get(task_id)
        if question and is_solved(state, question["id"]):
            return question["award_items"]
        if milestone and state["lifetime_words"] >= milestone["words"]:
            return [(CONFIG["coin_item_id"], milestone["coin_count"])]
        return None

    result = event_tasks.claim_listed(task_ids, claimed_before, reward_of, add_item,
                                      lambda task_id: state_store.mark_monkey_typer_task_claimed(account_id, task_id))
    state_store.save_monkey_typer_state(account_id, CONFIG["activity_id"], **state)
    return result
