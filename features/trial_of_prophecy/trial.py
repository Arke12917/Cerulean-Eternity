# Trial of Prophecy stages and rewards.

from typing import Optional
import os

import state_store
import gamedata

# The Trial of Prophecy tables, taken from the game's own config.
_PATH = os.path.join(gamedata.DATA_DIR, "trial_of_prophecy.json")
# The two trials and their stages.
DATA = gamedata.read_json(_PATH)

# Trial id -> the trial (A or B), each of five stages.
TRIALS = {t["id"]: t for t in DATA["trials"]}
# Stage id (1 to 10) -> its row of the game's climbing tower table.
POINTS = {p["id"]: p for p in DATA["points"]}
# Episode id -> the stage that is fought in it.
BY_EPI = {p["epi_id"]: p for p in DATA["points"]}
# The challenge type that the game gives the Trial of Prophecy.
CHALLENGE_TYPE = 18
# The condition types that unlock trials and stages: an episode was passed, and an episode has this many stars.
COND_EPISODE_PASSED, COND_EPISODE_STARS = 1024, 1128


# The route of each stage by its episode id: the tower, floor and room it is fought in, and its stars.
def routes() -> dict:
    out = {}
    for p in DATA["points"]:
        out[p["epi_id"]] = dict(
            tower_id=p["tower_id"], floor_id=p["floor_id"], room_num=p["room_num"], room_id=p["room_id"], cur_tp_dir=0,
            star_conditions=[dict(c) for c in p["star_conditions"]], trial_id=p["id"], trial_group=p["group"], serial=p["serial"],
            scene_logic=p["scene_logic"], star_rewards=p["star_rewards"])
    return out


# The Trial of Prophecy record of the account, with the table of its stages there.
def load(account_id: str) -> dict:
    s = state_store.get_trial(account_id)
    s.setdefault("stages", {})
    return s


# Stores the Trial of Prophecy record `s` of the account.
def save(account_id: str, s: dict) -> None:
    state_store.set_trial(account_id, s)


# The record of the stage with the episode `epi_id` in `s`: its stars as a bit mask and whether it was passed.
def rec(s: dict, epi_id: int) -> dict:
    return s["stages"].get(str(epi_id)) or {"star": 0, "passed": False}


# How many stars the stage with the episode `epi_id` has in `s`.
def star_count(s: dict, epi_id: int) -> int:
    return bin(int(rec(s, epi_id)["star"])).count("1")


# Whether the unlock condition `cond` holds for the record `s`; no condition always holds.
# `episode_passed` tells whether an episode outside this mode was passed.
# An unknown condition type is an error, so a new type is noticed.
def _cond_met(s: dict, cond: Optional[dict], episode_passed) -> bool:
    if not cond:
        return True
    t, epi = cond["type"], cond["params"][0]
    if t == COND_EPISODE_STARS:
        return star_count(s, epi) >= cond["value"]
    if t == COND_EPISODE_PASSED:
        return bool(rec(s, epi)["passed"]) if epi in BY_EPI else bool(episode_passed(epi))
    raise ValueError(f"unhandled trial condition type {t}")


# Whether the trial `trial_id` is open for the record `s`.
def trial_open(s: dict, trial_id: int, episode_passed) -> bool:
    return _cond_met(s, TRIALS[trial_id].get("condition"), episode_passed)


# The stage `point_id` in the form the game lists it: its stars, whether it was passed and whether it is open.
def entry(s: dict, point_id: int, episode_passed) -> dict:
    p = POINTS[point_id]
    r = rec(s, p["epi_id"])
    return {"id": point_id, "star": int(r["star"]), "passed": bool(r["passed"]), "tip": False,
            "condition_open": trial_open(s, p["group"], episode_passed),
            "front_open": _cond_met(s, p.get("condition"), episode_passed)}


# All the stages in the form the game lists them, ordered by id.
def entries(s: dict, episode_passed) -> list:
    return [entry(s, i, episode_passed) for i in sorted(POINTS)]


# Adds a pass of the stage with the episode `epi_id` and the stars `mask` to `s`.
# The stars only grow, and a bit that is new pays its one-time reward.
# Returns the new bits, the rewards and the ids of the stages whose entry changed.
def record_result(s: dict, epi_id: int, mask: int) -> dict:
    p = BY_EPI[epi_id]
    r = s["stages"].setdefault(str(epi_id), {"star": 0, "passed": False})
    old = int(r["star"])
    new_bits = [i for i in range(len(p["star_conditions"])) if (mask >> i) & 1 and not (old >> i) & 1]
    r["star"] = old | int(mask)
    r["passed"] = True
    rewards = []
    for i in new_bits:
        rewards.extend([list(x) for x in p["star_rewards"][i]])
    changed = [p["id"]] + [q["id"] for q in DATA["points"] if q["pre_id"] == p["id"]]
    if star_count(s, epi_id) >= 3:
        changed += [q["id"] for q in DATA["points"] if q["group"] != p["group"] and q["serial"] == 1]
    return {"new_bits": new_bits, "rewards": rewards, "changed": sorted(set(changed))}
