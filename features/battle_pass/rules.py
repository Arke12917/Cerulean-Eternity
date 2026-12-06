# The season calendar, each account's pass and task progress, rewards, level buying and the paid tiers.

import calendar
import os
from typing import Optional

import clock
import gamedata
import state_store
from core import daily_reset, task_states

# The season table: levels and rewards, task lists and the products that unlock the paid tiers.
DATA = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "battle_pass.json"))
SEASON = DATA["season"]                                       # levels, experience limits, prices and tier rewards
LEVELS = {int(level["lv"]): level for level in SEASON["levels"]}    # level number -> its rewards
MAX_LV = max(LEVELS)                                          # the highest level
TASKS = {int(task_id): task for task_id, task in DATA["tasks"].items()}    # task id -> type, target and rewards

# Days a season lasts: six weeks, then a new one starts with everything reset.
CYCLE_DAYS = 42
# The start of the first season: Monday 19 October 2026, 05:00 UTC.
# The game's client code carries the same time to count down the days left, so both must change together.
_ANCHOR_TS = calendar.timegm((2026, 10, 19, 5, 0, 0))

# Reward items that are not given as items, in the game's item names:
EXP_ITEM = 12              # "Calculation Capabilities": pass experience
DAILY_POINT_ITEM = 8       # "Daily Quest Points": counted toward the daily point tasks
WEEKLY_POINT_ITEM = 9      # "Weekly Quest Points": the same for the week

# Task types, in the game's condition numbers:
COND_GET_AWARD = 1004         # collect quest points
COND_KILL_MONSTER = 1013      # defeat enemies
COND_DAILY_LOGIN = 1014       # log in on a number of days
COND_COST_ITEM = 1027         # spend an item (the task's "param"), counted per period
COND_DRAW = 1066              # make Retrieval draws
COND_COST_HISTORY = 1120      # spend an item (the "param") in total during the season
COND_PVP_STARS = 1126         # earn Core Area stars in one rotation
COND_CONFLATE = 1127          # combine materials
COND_BUILDING_TASK = 1150     # complete a building commission
COND_OPEN_FATE_CHEST = 1136   # open a Chest of Fate in the Tome of Fate (the game's "curse_get_destiny_grade_level")
# The item whose lifetime spending a season task counts (the Seal of Fate).
SEAL_OF_FATE_ITEM = 28

# A task's reset period: daily, weekly or the whole season. These letters start the saved field names ("d_prog").
DAILY, WEEKLY, SEASONAL = "d", "w", "s"

# The answers' error numbers. Only 0 is in the game's error table, so a refusal shows no message.
OK = 0                     # done
REFUSED = 1                # not allowed now
NOT_ENOUGH_CURRENCY = 2    # too little of the season currency to buy levels

# The pass status the game receives: the season is open.
OPEN_STATUS = 0


# Calendar

# The number of the game day at `now` (the current time if not given; a parameter for tests).
def day_index(now: Optional[int] = None) -> int:
    return daily_reset.day_index(int(clock.time()) if now is None else now)


# The number of the week at `now`; weeks start on Monday at the daily reset.
def week_index(now: Optional[int] = None) -> int:
    return (day_index(now) + daily_reset.DAYS_FROM_MONDAY_TO_1970) // daily_reset.DAYS_PER_WEEK


# The number of the season at `now`, counting from the first one.
def cycle_index(now=None) -> int:
    return (day_index(now) - day_index(_ANCHOR_TS)) // CYCLE_DAYS


# When the season at `now` starts and ends. Nothing calls it (on the list of unused things).
def cycle_bounds(now=None) -> tuple[int, int]:
    start = _ANCHOR_TS + cycle_index(now) * CYCLE_DAYS * daily_reset.DAY_SECONDS
    return start, start + CYCLE_DAYS * daily_reset.DAY_SECONDS


# The day of the week at `now`, 1 (Monday) to 7, which picks the day's random tasks.
def weekday(now=None) -> int:
    return (day_index(now) + daily_reset.DAYS_FROM_MONDAY_TO_1970) % daily_reset.DAYS_PER_WEEK + 1


# Saved progress

# A new season's pass: level 1, nothing claimed and no paid tier.
# "sel" and "sel_senior" are the levels whose choose-one reward was taken, free and paid.
def _fresh_pass(cycle: int, week: int) -> dict:
    return {"cycle": cycle, "week": week, "exp": 0, "lv": 1, "week_exp": 0, "senior": False, "special": False,
            "claimed": [], "claimed_senior": [], "sel": [], "sel_senior": []}


# A new season's task progress.
def _fresh_tasks(cycle: int, day: int, week: int) -> dict:
    return {"cycle": cycle, "day": day, "week": week, "d_prog": {}, "w_prog": {}, "s_prog": {}, "d_claimed": [],
            "w_claimed": [], "s_claimed": [], "d_points": 0, "w_points": 0, "login_days": []}


# The account's (pass, task progress) at `now`, with the daily, weekly and season resets applied.
# Nothing is saved until save() is called.
def load(account_id: str, now=None) -> tuple[dict, dict]:
    cycle, day, week = cycle_index(now), day_index(now), week_index(now)
    saved = state_store.get_battle_pass(account_id)
    pass_state, tasks = saved.get("pass"), saved.get("tasks")
    if not pass_state or pass_state.get("cycle") != cycle:
        pass_state = _fresh_pass(cycle, week)
        tasks = _fresh_tasks(cycle, day, week)
    if not tasks or tasks.get("cycle") != cycle:
        tasks = _fresh_tasks(cycle, day, week)
    if pass_state.get("week") != week:
        pass_state["week"], pass_state["week_exp"] = week, 0
    tasks.setdefault("s_claimed", [])
    if tasks.get("week") != week:
        tasks.update(week=week, w_prog={}, w_claimed=[], w_points=0, login_days=[])
    if tasks.get("day") != day:
        tasks.update(day=day, d_prog={}, d_claimed=[], d_points=0)
    return pass_state, tasks


# Saves the pass and task progress.
def save(account_id: str, pass_state: dict, tasks: dict) -> None:
    state_store.set_battle_pass(account_id, {"pass": pass_state, "tasks": tasks})


# Messages

# The whole pass as the game receives it.
def data_body(pass_state: dict) -> dict:
    return {"id": SEASON["id"], "exp": pass_state["exp"], "lv": pass_state["lv"], "is_senior": pass_state["senior"],
            "is_special": pass_state["special"], "reward_id": list(pass_state["claimed"]),
            "senior_reward_id": list(pass_state["claimed_senior"]), "exp_week_get": pass_state["week_exp"],
            "status": OPEN_STATUS, "select_reward_id": list(pass_state["sel"]),
            "special_select_reward_id": list(pass_state["sel_senior"])}


# The level and experience update.
def exp_body(pass_state: dict) -> dict:
    return {"exp": pass_state["exp"], "lv": pass_state["lv"], "exp_week_get": pass_state["week_exp"]}


# Levels and rewards

# Adds pass experience and levels up. Task experience is `capped` per week; paid tiers' is not.
# Returns the experience counted. At the highest level it piles up for the repeating reward.
def add_exp(pass_state: dict, amount: int, capped: bool = True) -> int:
    amount = int(amount)
    if amount <= 0:
        return 0
    if capped:
        amount = max(0, min(amount, SEASON["week_max_exp"] - pass_state["week_exp"]))
        pass_state["week_exp"] += amount
    pass_state["exp"] += amount
    while pass_state["lv"] < MAX_LV and pass_state["exp"] >= SEASON["grade_exp"]:
        pass_state["exp"] -= SEASON["grade_exp"]
        pass_state["lv"] += 1
    return amount


# Splits reward rows into (items to give, pass experience). `_pass_state` is not used.
def _grants_from(items: list, _pass_state: dict) -> tuple[list, int]:
    given, experience = [], 0
    for item, count in items:
        if item == EXP_ITEM:
            experience += count
        else:
            given.append((item, count))
    return given, experience


# A level's free or paid rewards.
def _level_items(level: int, paid_track: bool) -> list:
    row = LEVELS.get(level) or {}
    return row.get("senior" if paid_track else "normal") or []


# `value` when it is a whole number, else None: a request that left a field out, which must be refused and not crash.
def _whole(value) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# Claims a reached level's unclaimed rewards, the paid ones too with the paid tier. Returns (error number, items).
def claim_level(pass_state: dict, level) -> tuple[int, list]:
    level = _whole(level)
    if level is None or level not in LEVELS or level > pass_state["lv"]:
        return REFUSED, []
    items = []
    if level not in pass_state["claimed"] and _level_items(level, False):
        pass_state["claimed"].append(level)
        items += _level_items(level, False)
    if pass_state["senior"] and level not in pass_state["claimed_senior"] and _level_items(level, True):
        pass_state["claimed_senior"].append(level)
        items += _level_items(level, True)
    return (OK if items else REFUSED), items


# Claims every reached level at once. Always succeeds, even with nothing left.
def claim_all_levels(pass_state: dict) -> tuple[int, list]:
    items = []
    for level in sorted(LEVELS):
        if level > pass_state["lv"]:
            break
        error_number, level_items = claim_level(pass_state, level)
        if not error_number:
            items += level_items
    return OK, items


# Takes a reached level's choose-one reward `choice_id` from the free or paid track. Returns (error number, items).
def select_reward(pass_state: dict, level, choice_id: Optional[int], paid_track: bool) -> tuple[int, list]:
    level = _whole(level)
    if level is None:
        return REFUSED, []
    row = LEVELS.get(level) or {}
    offer = row.get("select_senior" if paid_track else "select")
    taken = pass_state["sel_senior" if paid_track else "sel"]
    not_allowed = level > pass_state["lv"] or level in taken or (paid_track and not pass_state["senior"])
    if not offer or not_allowed:
        return REFUSED, []
    choice = next((option for option in offer["choices"] if option[0] == choice_id), None)
    if not choice:
        return REFUSED, []
    taken.append(level)
    return OK, [(choice[1], choice[2])]    # each option is (choice id, item, count)


# Buys `count` levels with the season's currency. Returns (error number, price).
def buy_levels(pass_state: dict, count, balance: int) -> tuple[int, int]:
    count = _whole(count)
    if count is None or count <= 0 or pass_state["lv"] + count > SEASON["buy_max_grade"]:
        return REFUSED, 0
    cost = count * SEASON["cost_count"]
    if balance < cost:
        return NOT_ENOUGH_CURRENCY, 0
    pass_state["lv"] += count
    return OK, cost


# At the highest level, trades extra experience for the repeating reward. Returns (error number, items).
def claim_circulate(pass_state: dict) -> tuple[int, list]:
    if pass_state["lv"] < MAX_LV or pass_state["exp"] < SEASON["circulate_exp"]:
        return REFUSED, []
    pass_state["exp"] -= SEASON["circulate_exp"]
    return OK, list(SEASON["circulate"])


# The paid tier a store product unlocks, or None.
def tier_for_key(product_key: Optional[str]) -> Optional[int]:
    for tier, keys in DATA["buy_keys"].items():
        if product_key in keys:
            return int(tier)
    return None


# Unlocks tier 1 (the paid track), 2 (the upgrade, needs tier 1) or 3 (both at once) and gives its rewards.
# Returns (error number, items, experience).
def buy_tier(pass_state: dict, tier: int) -> tuple[int, list, int]:
    if tier == 1 and not pass_state["senior"]:
        pass_state["senior"] = True
    elif tier == 2 and pass_state["senior"] and not pass_state["special"]:
        pass_state["special"] = True
    elif tier == 3 and not pass_state["senior"]:
        pass_state["senior"] = pass_state["special"] = True
    else:
        return REFUSED, [], 0
    items, experience = _grants_from(SEASON["buy"][str(tier)], pass_state)
    if experience:
        add_exp(pass_state, experience, capped=False)
    return OK, items, experience


# Tasks

# The random daily tasks offered on the day at `now`.
def random_daily_ids(now=None) -> list:
    return list(DATA["random_by_weekday"].get(str(weekday(now)), []))


# Every task that is random on some day.
def _all_random() -> set:
    return {task_id for task_ids_of_day in DATA["random_by_weekday"].values() for task_id in task_ids_of_day}


# A task's reset period, or None for an id in no list. Any day's random tasks count as daily.
def period_of(task_id: int, now=None) -> Optional[str]:
    daily = (DATA["daily"], DATA["daily_points"], random_daily_ids(now), _all_random())
    if any(task_id in group for group in daily):
        return DAILY
    if task_id in DATA["weekly"] or task_id in DATA["weekly_points"]:
        return WEEKLY
    if task_id in DATA["season_tasks"]:
        return SEASONAL
    return None


# The tasks offered at `now`.
def task_ids(now=None) -> list:
    return (list(DATA["daily"]) + random_daily_ids(now) + list(DATA["daily_points"]) + list(DATA["weekly"])
            + list(DATA["weekly_points"]) + list(DATA["season_tasks"]))


# Whether this is a battle pass task id.
def is_task(task_id: int) -> bool:
    return task_id in TASKS


# How far a task is.
def progress(tasks: dict, task_id: int) -> int:
    task = TASKS[task_id]
    period = period_of(task_id)
    if task["type"] == COND_GET_AWARD:
        points = {DAILY_POINT_ITEM: "d_points", WEEKLY_POINT_ITEM: "w_points"}.get(task["param"])
        return tasks[points] if points else 0
    if task["type"] == COND_DAILY_LOGIN:
        if period == WEEKLY:
            return len(tasks["login_days"])
        return 1 if tasks["day"] in tasks["login_days"] else 0
    return int(tasks[period + "_prog"].get(str(task_id), 0)) if period else 0


# A task's state: claimed, claimable or in progress.
def state_of(tasks: dict, task_id: int) -> int:
    period = period_of(task_id)
    if period and task_id in tasks[period + "_claimed"]:
        return task_states.CLAIMED
    if progress(tasks, task_id) >= TASKS[task_id]["value"]:
        return task_states.CLAIMABLE
    return task_states.IN_PROGRESS


# A task as the game receives it.
def task_entry(tasks: dict, task_id: int) -> dict:
    return {"id": task_id, "state": state_of(tasks, task_id), "progress": [{"id": task_id, "progress": progress(tasks, task_id)}]}


# Every offered task as the game receives it.
def task_entries(tasks: dict, now=None) -> list:
    return [task_entry(tasks, task_id) for task_id in task_ids(now)]


# The day's random tasks as the game receives them; no weekly tasks are random.
def random_task_body(now=None) -> dict:
    return {"daily_task_ids": random_daily_ids(now), "week_task_ids": []}


# Counts today as a login day.
def on_login(tasks: dict) -> None:
    if tasks["day"] not in tasks["login_days"]:
        tasks["login_days"].append(tasks["day"])


# Counts `amount` more of something toward offered tasks of this type; `item` picks the spend tasks of one item.
# Points and logins are counted elsewhere. Returns the changed task ids.
def on_event(tasks: dict, task_type: int, amount: int = 1, item: Optional[int] = None) -> list:
    changed = []
    offered = set(task_ids())
    for task_id, task in TASKS.items():
        counted_elsewhere = task["type"] in (COND_GET_AWARD, COND_DAILY_LOGIN)
        if task["type"] != task_type or counted_elsewhere or task_id not in offered:
            continue
        if task_type == COND_COST_ITEM and task["param"] != item:
            continue
        period = period_of(task_id)
        if period:
            progress_by_id = tasks[period + "_prog"]
            progress_by_id[str(task_id)] = int(progress_by_id.get(str(task_id), 0)) + amount
            changed.append(task_id)
    return changed


# Raises offered tasks of this type to `value`, never lowering them. Returns the changed task ids.
def set_value(tasks: dict, task_type: int, value: int, item: Optional[int] = None) -> list:
    changed = []
    offered = set(task_ids())
    for task_id, task in TASKS.items():
        if task["type"] != task_type or task_id not in offered or (item is not None and task["param"] != item):
            continue
        period = period_of(task_id)
        if period and int(tasks[period + "_prog"].get(str(task_id), 0)) < int(value):
            tasks[period + "_prog"][str(task_id)] = int(value)
            changed.append(task_id)
    return changed


# Claims one claimable task: experience and quest points are counted, other rewards returned. (error number, items).
def claim_task(pass_state: dict, tasks: dict, task_id: int) -> tuple[int, list]:
    period = period_of(task_id)
    if task_id not in TASKS or not period or state_of(tasks, task_id) != task_states.CLAIMABLE:
        return REFUSED, []
    tasks[period + "_claimed"].append(task_id)
    items = []
    for item, count in TASKS[task_id]["items"]:
        if item == EXP_ITEM:
            add_exp(pass_state, count, capped=True)
        elif item == DAILY_POINT_ITEM:
            tasks["d_points"] += count
        elif item == WEEKLY_POINT_ITEM:
            tasks["w_points"] += count
        else:
            items.append((item, count))
    return OK, items


# Claims every claimable task, again and again, because claimed points can complete point tasks.
# Returns (claimed ids, items).
def claim_all_tasks(pass_state: dict, tasks: dict) -> tuple[list, list]:
    items, claimed = [], []
    while True:
        ready = [task_id for task_id in task_ids() if state_of(tasks, task_id) == task_states.CLAIMABLE]
        if not ready:
            break
        for task_id in ready:
            error_number, task_items = claim_task(pass_state, tasks, task_id)
            if not error_number:
                claimed.append(task_id)
                items += task_items
    return claimed, items
