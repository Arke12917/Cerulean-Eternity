# The Infinite Multiverse tables, each account's stage results, scores, rewards and tasks.
# Peripheral Area results are kept for good. Core Area stages start over every week.
# A Core Area "stage" is one zone of a rotation, saved under the code rotation * 10 + zone.

import os
from typing import Callable, Optional

import clock
import gamedata
import state_store
from core import daily_reset, task_states

# The stage, rotation, reward and task tables.
DATA = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "weekly_multiverse.json"))
POINTS = {int(stage): point for stage, point in DATA["points"].items()}    # stage id -> its fight data
FIXED = sorted(DATA["fixed"], key=lambda row: row["pos"])                 # Peripheral Area rows, in screen order
FIXED_BY_EPI = {row["epi_id"]: row for row in FIXED}                      # the same rows by stage id
PVP = DATA["pvp"]                                                         # everything about the Core Area
SUMMARY = PVP["summary"]                                                  # its opening time and unlock condition
GROUPS = {int(group): data for group, data in PVP["groups"].items()}      # zone group -> its six stages and weights
SCHEDULE = {int(row): data for row, data in PVP["schedule"]["abroad"].items()}    # the weekly rotation table (Global)
CYCLE_GROUPS = {i + 1: cycle["groups"] for i, cycle in enumerate(PVP["cycles"])}    # rotation -> its two zone groups
ROW_CYCLE = {int(row): cycle for row, cycle in PVP["row_cycle"].items()}  # schedule row -> rotation (many repeat)
SEGMENTS = {segment["id"]: segment for segment in PVP["segments"]}        # difficulty segments (Global has one)
FRACTION_REWARDS = {int(s): rows for s, rows in PVP["fraction_rewards"].items()}    # segment -> [(stars, items)]
BUFFS = {int(group): buffs for group, buffs in DATA["buffs"].items()}     # buff group -> the buffs its stages apply
FIXED_TASKS = DATA["fixed_tasks"]                                         # Peripheral Area star tasks
PVP_TASKS = PVP["tasks"]                  # Core Area tasks; the game's data sets their target to 9999 to turn them off
TASKS = {task["id"]: task for task in FIXED_TASKS + PVP_TASKS}            # every weekly task by id

# The game's stage types for the two areas (its CHALLENGE_TYPE list). Nothing reads them (on the list of unused things).
CHALLENGE_FIXED, CHALLENGE_PVP = 11, 12
# The activity type of this mode in the activity list (the game's ACTY_TYPE.WEEK_ACTY).
ACTY_TYPE = 7
# The Core Area always runs in the game's second stage (WEEK_ACTY_PVP_STATE.OPEN_TWO_STAGE).
PVP_STATE_OPEN_TWO_STAGE = 3
# The player's Core Area state, in the game's WEEK_ACTY_PLAYER_PVP_STATE numbers.
PLAYER_LOCK, PLAYER_NOT_IN, PLAYER_NOT_IN_CHOOSE, PLAYER_IN = 1, 2, 3, 4
# The task condition type that counts Peripheral Area stars; the others count Core Area stars.
TASK_TYPE_FIXED_STARS = 1119
# The leaderboard's name.
RANK_NAME = "week_acty_pvp_score"
# The "kind" of a Peripheral Area stage in the stage table.
FIXED_KIND = "fixed"
# The saved stage layout in use; older saves are converted when loaded.
SAVE_FORMAT = 2

SCHEDULE_DAYS = 7    # days each row of the rotation table lasts
PERIOD_DAYS = 7      # days in a period; one row per period
# The score weights for time are given per this many seconds left.
SECOND_DIVISOR = 10
# Clearing one of the first three stages of a zone also stars the stages before it.
FILL_MAX_INDEX = 3
# Last week's best stars open stages ahead:
SKIP_MAX = 3          # at most this many
STARS_PER_SKIP = 3    # one for every this many stars

CYCLES = len(CYCLE_GROUPS)    # how many different rotations there are
ROWS = len(SCHEDULE)          # rows in the rotation table, after which it starts over
ZONES = 2                     # zones in each rotation

# Error numbers of reward claims. Only 0 is in the game's error table.
OK = 0
UNKNOWN = 1       # no such reward or task
NOT_READY = 2     # claimed already, or nothing to claim
NOT_REACHED = 3   # too few stars


# Stage tables

# Whether this stage belongs to the mode. Nothing calls it (on the list of unused things).
def is_weekly_point(epi_id) -> bool:
    return epi_id in POINTS


# Each stage's way in, in the form the server's stage routing uses.
def routes() -> dict:
    result = {}
    for epi_id, point in POINTS.items():
        result[epi_id] = dict(
            tower_id=point["tower_id"], floor_id=point["floor_id"], room_num=point["room_num"], room_id=point["room_id"],
            cur_tp_dir=0, star_conditions=[dict(condition) for condition in point["star_conditions"]],
            weekly_kind=point["kind"], weekly_fight_type=point["fight_type"], scene_logic=point["scene_logic"],
            time_limit=point.get("time_limit"))
    return result


# Calendar

# The number of the week-long period at `now` (the current time if not given), from the Core Area's opening.
def current_period(now: Optional[int] = None) -> int:
    now = int(clock.time() if now is None else now)
    span = PERIOD_DAYS * daily_reset.DAY_SECONDS
    return max(1, (now - SUMMARY["open_time_abroad"]) // span + 1)


# The rotation table row of a period; the table starts over after its last row.
def _schedule_row(period: int) -> int:
    row = PERIOD_DAYS * (period - 1) // SCHEDULE_DAYS + 1
    return row if row in SCHEDULE else ((row - 1) % ROWS) + 1


# The rotation in force in a period.
def cycle_for_period(period: int) -> int:
    return ROW_CYCLE[_schedule_row(period)]


# The zone groups of a period. Nothing calls it (on the list of unused things).
def period_groups(period: int) -> list:
    return CYCLE_GROUPS[cycle_for_period(period)]


# When a period starts and ends. Nothing calls it (on the list of unused things).
def period_window(period: int) -> tuple[int, int]:
    span = PERIOD_DAYS * daily_reset.DAY_SECONDS
    start = SUMMARY["open_time_abroad"] + span * (period - 1)
    return start, start + span


# The code a Core Area stage is saved under.
def stage_code(cycle: int, zone: int) -> int:
    return cycle * 10 + zone


# (rotation, zone) of a stage code, or (None, None) if it names no stage.
def decode_stage(code: int) -> tuple:
    try:
        cycle, zone = divmod(int(code), 10)
    except (TypeError, ValueError):
        return None, None
    return (cycle, zone) if 1 <= cycle <= CYCLES and 1 <= zone <= ZONES else (None, None)


# Saved state

# The account's saved results, with missing parts filled in and old saves converted. The caller saves.
def load(account_id: str) -> dict:
    saved = state_store.get_weekly(account_id)
    saved.setdefault("fixed", {})             # stage id -> {"score", "stars", "first"}
    saved.setdefault("claimed_tasks", [])
    pvp = saved.setdefault("pvp", {})
    pvp.setdefault("period", 0)
    pvp.setdefault("segment", PVP["segment_server"]["start_segment"])
    pvp.setdefault("participated", False)
    pvp.setdefault("stages", {})              # stage code -> {"eps": results per stage, "team": squad, ...}
    pvp.setdefault("claimed", [])             # star rewards claimed this week
    pvp.setdefault("periods_max_star", 0)     # the most stars this week, which star rewards are claimed against
    pvp.setdefault("is_new", False)
    if pvp.get("format") != SAVE_FORMAT:
        pvp["stages"] = _migrate_stages(pvp)
        pvp["format"] = SAVE_FORMAT
    return saved


# Saves the results.
def save(account_id: str, saved: dict) -> None:
    state_store.set_weekly(account_id, saved)


# Combines two saved records of one stage: the best score and every star of each; the first squad is kept.
def _merge_stage(first: dict, second: dict) -> dict:
    for epi_id, result in second["eps"].items():
        merged = first["eps"].setdefault(epi_id, {"score": 0, "stars": []})
        merged["score"] = max(int(merged["score"]), int(result.get("score", 0)))
        merged["stars"] = sorted(set(merged["stars"]) | set(result.get("stars") or []))
    if not first.get("team"):
        first["team"] = second.get("team") or []
    return first


# Converts stages saved by zone (keys 1 and 2) or by schedule row to rotation codes, merging the ones that meet.
def _migrate_stages(pvp: dict) -> dict:
    result: dict = {}
    for key, record in (pvp.get("stages") or {}).items():
        key = int(key)
        if key < 10:    # a zone of the period the save was in
            row, zone = _schedule_row(pvp.get("period") or current_period()), key
        else:
            row, zone = divmod(key, 10)
        cycle = ROW_CYCLE.get(row)
        if cycle is None or not 1 <= zone <= ZONES:
            continue
        code = str(stage_code(cycle, zone))
        record.setdefault("eps", {})
        record.setdefault("team", [])
        result[code] = _merge_stage(result[code], record) if code in result else record
    return result


# The saved record of a stage, created empty if needed.
def _stage(pvp: dict, code: int) -> dict:
    empty = {"eps": {}, "team": [], "history_max_star": 0, "is_new": False, "is_pop_reward": False}
    return pvp["stages"].setdefault(str(code), empty)


# Starts a new week if one has begun: Core Area results and squads are cleared and the star rewards reopen.
# Each stage remembers its best star count, which opens stages ahead. Returns whether the week changed.
def ensure_period(saved: dict, now=None) -> bool:
    pvp, period = saved["pvp"], current_period(now)
    if pvp["period"] == period:
        return False
    if pvp["period"]:    # nothing to clear on the first week
        for record in pvp["stages"].values():
            record["history_max_star"] = max(int(record.get("history_max_star", 0)), stage_stars(record))
            record["eps"] = {}
            record["team"] = []
    pvp.update(period=period, claimed=[], is_new=False, periods_max_star=0)
    return True


# Stars and scores

# The stars of one saved stage.
def stage_stars(record: dict) -> int:
    return sum(len(result.get("stars") or []) for result in record["eps"].values())


# A rotation's two zone records.
def _zones(pvp: dict, cycle: int) -> list:
    return [pvp["stages"].get(str(stage_code(cycle, zone))) or {"eps": {}} for zone in range(1, ZONES + 1)]


# A rotation's stars.
def cycle_stars(pvp: dict, cycle: int) -> int:
    return sum(stage_stars(record) for record in _zones(pvp, cycle))


# A rotation's total score.
def cycle_score(pvp: dict, cycle: int) -> int:
    return sum(int(result.get("score", 0)) for record in _zones(pvp, cycle) for result in record["eps"].values())


# The most stars in one rotation, which rewards, tasks and achievements count.
def best_cycle_stars(pvp: dict) -> int:
    return max([cycle_stars(pvp, cycle) for cycle in range(1, CYCLES + 1)] + [0])


# The best rotation score.
def best_cycle_score(pvp: dict) -> int:
    return max([cycle_score(pvp, cycle) for cycle in range(1, CYCLES + 1)] + [0])


# Every saved stage's stars. Nothing calls it (on the list of unused things).
def total_stars(pvp: dict) -> int:
    return sum(stage_stars(record) for record in pvp["stages"].values())


period_stars = best_cycle_stars    # the week's stars count as the best rotation's
period_score = best_cycle_score    # nothing reads it (on the list of unused things)


# A Peripheral Area stage's stars.
def fixed_stars(saved: dict, epi_id: int) -> list:
    return sorted(set((saved["fixed"].get(str(epi_id)) or {}).get("stars") or []))


# All Peripheral Area stars.
def total_fixed_stars(saved: dict) -> int:
    return sum(len(fixed_stars(saved, row["epi_id"])) for row in FIXED)


# Whether a Peripheral Area row is still locked: the stage before it needs a certain star, or enough stars.
def is_locked(saved: dict, row: dict) -> bool:
    previous = row["unlock_epi_id"]
    if not previous:
        return False
    stars = fixed_stars(saved, previous)
    if row["unlock_epi_star"] and row["unlock_epi_star"] not in stars:
        return True
    return len(stars) < row["unlock_epi_star_num"]


# A Peripheral Area row as the game receives it.
def fixed_row(saved: dict, row: dict) -> dict:
    record = saved["fixed"].get(str(row["epi_id"])) or {}
    return {"index": row["id"], "is_lock": is_locked(saved, row), "fraction_num": int(record.get("score", 0)),
            "star_reward": [], "star_map": fixed_stars(saved, row["epi_id"]), "first_reward": bool(record.get("first")),
            "epi_id": row["epi_id"]}


# Every Peripheral Area row.
def fixed_rows(saved: dict) -> list:
    return [fixed_row(saved, row) for row in FIXED]


# Core Area

# The Core Area opens once its unlock stage has a Peripheral star.
def pvp_unlocked(saved: dict) -> bool:
    condition = SUMMARY["condition"]
    return bool(condition) and bool(fixed_stars(saved, condition["params"][0]))


# (rotation, zone, group) of a stage code that holds this stage, or None.
def locate(code: int, epi_id: int) -> Optional[tuple]:
    cycle, zone = decode_stage(code)
    if cycle is None:
        return None
    group = CYCLE_GROUPS[cycle][zone - 1]
    return (cycle, zone, group) if epi_id in GROUPS[group]["episodes"] else None


# The same for the rotation in force in a period.
def locate_current(epi_id: int, period: int) -> Optional[tuple]:
    cycle = cycle_for_period(period)
    for zone, group in enumerate(CYCLE_GROUPS[cycle], 1):
        if epi_id in GROUPS[group]["episodes"]:
            return cycle, zone, group
    return None


# How many stages of a zone are open: one past the last cleared, plus the skip earned by last week's stars.
def open_reach(record: dict, episodes: list) -> int:
    cleared = [position for position, epi_id in enumerate(episodes, 1) if (record["eps"].get(str(epi_id)) or {}).get("stars")]
    skip = min(SKIP_MAX, int(record.get("history_max_star", 0)) // STARS_PER_SKIP)
    return min(len(episodes), (max(cleared) if cleared else 0) + 1 + skip)


# One zone of one rotation as the game receives it.
def _zone_entry(pvp: dict, cycle: int, zone: int, group: int) -> dict:
    code = stage_code(cycle, zone)
    record = pvp["stages"].get(str(code)) or {"eps": {}, "team": []}
    episodes = GROUPS[group]["episodes"]
    reach = open_reach(record, episodes)
    results = []
    for position, epi_id in enumerate(episodes, 1):
        result = record["eps"].get(str(epi_id)) or {}
        results.append({"epi_index": position, "epi_id": epi_id, "epi_fraction": int(result.get("score", 0)),
                        "is_open": epi_id in POINTS and position <= reach,    # some stages have no fight data
                        "epi_star": sorted(set(result.get("stars") or []))})
    return {"epi_stage": code, "epi_data": results, "buddy_team": [dict(m) for m in record.get("team") or []],
            "epi_group_id": group, "history_max_star": int(record.get("history_max_star", 0)), "is_new": False,
            "is_pop_reward": False}


# The player's Core Area data. Also starts a new week and raises the week's best stars; the caller saves.
def pvp_player_data(saved: dict, now=None) -> dict:
    ensure_period(saved, now)
    pvp = saved["pvp"]
    if not pvp_unlocked(saved):
        state = PLAYER_LOCK
    else:
        state = PLAYER_IN if pvp["participated"] else PLAYER_NOT_IN
    stages = [_zone_entry(pvp, cycle, zone, group)
              for cycle in range(1, CYCLES + 1) for zone, group in enumerate(CYCLE_GROUPS[cycle], 1)]
    pvp["periods_max_star"] = max(int(pvp["periods_max_star"]), best_cycle_stars(pvp), max(pvp["claimed"] or [0]))
    return {"state": state, "segment": pvp["segment"], "fraction": best_cycle_score(pvp), "epi_list": stages,
            "buddy_add_ratio": SUMMARY["buddy_add_ratio"], "choose_cnt": SUMMARY["change_segment_cnt"],
            "open_segment_list": sorted(SEGMENTS), "periods": pvp["period"], "all_star": best_cycle_stars(pvp),
            "is_get_reward": bool(pvp["claimed"]), "star_award": sorted(pvp["claimed"]),
            "periods_max_star": int(pvp["periods_max_star"]), "is_new": False}


# The whole Core Area message.
def pvp_body(saved: dict, now=None) -> dict:
    return {"acty_pvp_state": PVP_STATE_OPEN_TWO_STAGE, "player_data": pvp_player_data(saved, now)}


# One squad member as saved.
def _member(member: dict) -> dict:
    return {"buddy_pos": int(member.get("buddy_pos") or 0), "buddy_id": int(member.get("buddy_id") or 0),
            "rune_pos": [int(slot) for slot in (member.get("rune_pos") or [])],
            "is_first_pos": bool(member.get("is_first_pos"))}


# Saves a zone's squad. Returns False for an unknown stage code.
def set_formation(saved: dict, code: int, team: list) -> bool:
    if decode_stage(code)[0] is None:
        return False
    _stage(saved["pvp"], int(code))["team"] = [_member(member) for member in team or []]
    return True


# Starts a zone over: results, squad and recorded potential. Returns False for an unknown stage code.
def reset_stage(saved: dict, code: int) -> bool:
    if decode_stage(code)[0] is None:
        return False
    record = _stage(saved["pvp"], int(code))
    record["eps"] = {}
    record["team"] = []
    record.pop("pot", None)
    return True


# Claims the week's reward for reaching `stars`. Returns (error number, items); the caller saves.
def claim_period_reward(saved: dict, stars) -> tuple[int, list]:
    pvp = saved["pvp"]
    rows = {int(needed): items for needed, items in FRACTION_REWARDS.get(int(pvp["segment"]), [])}
    if int(stars) not in rows:
        return UNKNOWN, []
    if int(stars) in pvp["claimed"]:
        return NOT_READY, []
    if int(pvp["periods_max_star"]) < int(stars):
        return NOT_REACHED, []
    pvp["claimed"].append(int(stars))
    return OK, [tuple(item) for item in rows[int(stars)]]


# Claims every reached and unclaimed weekly reward. Returns (error number, items); the caller saves.
def claim_all_period_rewards(saved: dict) -> tuple[int, list]:
    pvp = saved["pvp"]
    items: list = []
    for needed, award in FRACTION_REWARDS.get(int(pvp["segment"]), []):
        if int(pvp["periods_max_star"]) >= int(needed) and int(needed) not in pvp["claimed"]:
            pvp["claimed"].append(int(needed))
            items.extend(tuple(item) for item in award)
    return (OK, items) if items else (NOT_READY, [])


# Fight results

# The score breakdown of a fight. The game's data has no score formula, so this is this server's own fit.
# It gives points for the squad's health left (`hp_ratio`, 0 to 1) and for seconds left on the time limit.
# A loss scores 0.
def fractions(weights: dict, win: bool, elapsed: float, time_limit: int, hp_ratio: float) -> dict:
    if not win:
        return {"monster_wave_fraction": 0, "damage_fraction": 0, "buddy_hp_ratio_fraction": 0, "second_fraction": 0}
    remaining = max(0, int(time_limit - elapsed)) if time_limit else 0
    life = int(round(weights["live"] * max(0.0, min(1.0, hp_ratio)) * 100))
    time_points = weights["fixed_second"] + (weights["second"] * remaining) // SECOND_DIVISOR
    return {"monster_wave_fraction": 0, "damage_fraction": 0, "buddy_hp_ratio_fraction": life, "second_fraction": time_points}


# A field of a stage's own row (Peripheral) or of its zone group (Core), or None.
def _stage_field(epi_id: int, name: str):
    point = POINTS.get(epi_id)
    if not point:
        return None
    if point["kind"] == FIXED_KIND:
        return FIXED_BY_EPI[epi_id][name]
    for group in GROUPS.values():
        if epi_id in group["episodes"]:
            return group[name]
    return None


# A stage's score weights.
def weights_of(epi_id: int) -> Optional[dict]:
    return _stage_field(epi_id, "weights")


# The buffs a stage applies in the fight.
def buff_ids(epi_id: int) -> list:
    return list(BUFFS.get(_stage_field(epi_id, "buff_group") or 0, []))


# A fight's score: the breakdown's sum.
def total(breakdown: dict) -> int:
    return sum(int(points) for points in breakdown.values())


# Records a Peripheral Area win: best score and all stars so far.
def _record_fixed(saved: dict, epi_id: int, score: int, stars: list) -> dict:
    record = saved["fixed"].setdefault(str(epi_id), {"score": 0, "stars": [], "first": False})
    new = [star for star in stars if star not in record["stars"]]
    best = score > int(record["score"])
    record["score"] = max(int(record["score"]), int(score))
    record["stars"] = sorted(set(record["stars"]) | set(stars))
    record["first"] = True
    return {"new_stars": new, "best": best, "stage": None}


# Keeps the fastest clear time of a result, in whole seconds. Returns whether it improved.
def _record_time(result: dict, elapsed) -> bool:
    if elapsed is None or elapsed <= 0:
        return False
    seconds = max(1, int(round(elapsed)))
    if result.get("time") and seconds >= int(result["time"]):
        return False
    result["time"] = seconds
    return True


# Gives every earlier stage of the zone all its stars. Returns the stages that gained one.
def _fill_earlier(record: dict, episodes: list, epi_id: int) -> list:
    if episodes.index(epi_id) >= FILL_MAX_INDEX:
        return []
    filled = []
    for earlier in episodes[:episodes.index(epi_id)]:
        if earlier not in POINTS:
            continue
        every_star = list(range(1, len(POINTS[earlier]["star_conditions"]) + 1))
        result = record["eps"].setdefault(str(earlier), {"score": 0, "stars": []})
        if set(every_star) - set(result["stars"]):
            filled.append(earlier)
            result["stars"] = every_star
    return filled


# Records a win with its score and stars.
# Core Area wins go into the stage the game named (`stage_code_hint`) or the current rotation's.
# A new best time on a zone's last stage also records each squad member's potential, from `potential_of(character)`.
# Returns what was new; the caller saves.
def record_result(saved: dict, epi_id, score: int, stars: list, stage_code_hint=None, now=None, elapsed=None,
                  potential_of: Optional[Callable] = None) -> dict:
    if POINTS[epi_id]["kind"] == FIXED_KIND:
        return _record_fixed(saved, epi_id, score, stars)
    ensure_period(saved, now)
    pvp = saved["pvp"]
    where = (locate(stage_code_hint, epi_id) if stage_code_hint else None) or locate_current(epi_id, pvp["period"])
    if where is None:
        return {"new_stars": [], "best": False, "stage": None, "filled": []}
    cycle, zone, group = where
    code = stage_code(cycle, zone)
    record = _stage(pvp, code)
    result = record["eps"].setdefault(str(epi_id), {"score": 0, "stars": []})
    new = [star for star in stars if star not in result["stars"]]
    best = score > int(result["score"])
    result["score"] = max(int(result["score"]), int(score))
    result["stars"] = sorted(set(result["stars"]) | set(stars))
    episodes = GROUPS[group]["episodes"]
    if _record_time(result, elapsed) and potential_of is not None and epi_id == episodes[-1]:
        record["pot"] = {str(int(m["buddy_id"])): int(potential_of(int(m["buddy_id"])))
                         for m in record.get("team") or [] if int(m.get("buddy_id") or 0) > 0}
    filled = _fill_earlier(record, episodes, epi_id)
    record["history_max_star"] = max(int(record.get("history_max_star", 0)), stage_stars(record))
    pvp["periods_max_star"] = max(int(pvp["periods_max_star"]), best_cycle_stars(pvp))
    return {"new_stars": new, "best": best, "stage": code, "filled": filled}


# Tasks

# How far a task is: Peripheral Area stars, or the week's Core Area stars.
def task_progress(saved: dict, task: dict) -> int:
    if task["condition"]["type"] == TASK_TYPE_FIXED_STARS:
        return total_fixed_stars(saved)
    return period_stars(saved["pvp"])


# A task as the game receives it; progress stops at the target.
def task_entry(saved: dict, task: dict) -> dict:
    progress = task_progress(saved, task)
    condition = task["condition"]
    if task["id"] in saved["claimed_tasks"]:
        state = task_states.CLAIMED
    elif progress >= condition["value"]:
        state = task_states.CLAIMABLE
    else:
        state = task_states.IN_PROGRESS
    return {"id": task["id"], "state": state,
            "progress": [{"id": condition["id"], "progress": min(int(progress), int(condition["value"]))}]}


# Every weekly task as the game receives it.
def task_entries(saved: dict) -> list:
    return [task_entry(saved, task) for task in FIXED_TASKS + PVP_TASKS]


# Claims a finished task. Returns (error number, items); the caller saves.
def claim_task(saved: dict, task_id: int) -> tuple[int, list]:
    task = TASKS.get(task_id)
    if task is None:
        return UNKNOWN, []
    if task_entry(saved, task)["state"] != task_states.CLAIMABLE:
        return NOT_READY, []
    saved["claimed_tasks"].append(task_id)
    return OK, [tuple(item) for item in task["award"]]


# Other accounts, read without loading their saves

# A saved profile's stages, with zone keys from older saves read as rotation codes (without changing the save).
def _stages_of(profile: dict) -> dict:
    pvp = (((profile or {}).get("weekly") or {}).get("pvp")) or {}
    stages = pvp.get("stages") or {}
    if any(int(key) < 10 for key in stages):
        cycle = cycle_for_period(pvp.get("period") or current_period())
        stages = {str(stage_code(cycle, int(key))) if int(key) < 10 else key: value for key, value in stages.items()}
    return stages


# One account's leaderboard result for a rotation: its stars and the squads of both zones, with recorded potential.
# The boss time adds both zones' last stages, and is None unless both are recorded.
def board_entry(profile: dict, cycle: int) -> dict:
    stages = _stages_of(profile)
    times, squad = [], []
    for zone, group in enumerate(CYCLE_GROUPS[cycle], 1):
        record = stages.get(str(stage_code(cycle, zone))) or {}
        boss = GROUPS[group]["episodes"][-1]
        seconds = ((record.get("eps") or {}).get(str(boss)) or {}).get("time")
        times.append(int(seconds) if seconds else None)
        potential = record.get("pot") or {}
        for member in sorted(record.get("team") or [], key=lambda m: int(m.get("buddy_pos") or 0)):
            character = int(member.get("buddy_id") or 0)
            if character > 0:
                squad.append({"buddy_id": character,
                              "pot": int(potential[str(character)]) if str(character) in potential else None})
    return {"stars": cycle_stars({"stages": stages}, cycle), "boss_time": sum(times) if all(times) else None,
            "squad": squad}


# A profile's best rotation score. Nothing calls it (on the list of unused things).
def rank_value(profile: dict) -> int:
    stages = _stages_of(profile)
    return best_cycle_score({"stages": stages}) if stages else 0
