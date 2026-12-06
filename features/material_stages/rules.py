# Material stage drops, rewards and star records.

import random
from typing import Optional

import state_store
from features.material_stages import data


# The drop table used: the one named, if it exists, else the stage's default.
def drop_table(stage: int, group: Optional[int] = None) -> list:
    chosen = group if group in data.DROP_GROUPS else data.STAGE_DROP_GROUP.get(stage)
    return data.DROP_GROUPS.get(chosen, [])


# `times` runs of a drop table added together, as the game's award entries.
# Each item draws a count between its lowest ("num") and highest ("limit") once per run.
def roll_drops(table: list, times: int = 1) -> list:
    times = max(1, int(times or 1))
    awards = []
    for row in table:
        least = int(row.get("num", 0))
        most = int(row.get("limit", least))
        if most < least:
            least, most = most, least
        count = sum(random.randint(least, most) for _run in range(times))
        if count > 0:
            awards.append({"id": row["id"], "count": count})
    return awards


# Whether a stage's first-clear reward is still due: logged in with no stars on it yet counts as cleared before.
def first_clear_due(account_id: str, stage: int) -> bool:
    entry = data.ID_BY_STAGE.get(stage)
    return not (account_id and entry is not None and state_store.get_material_point_stars(account_id, entry))


# A stage's star goals as the game receives them, with the ones earned. `entry` is its number in the stage list.
def star_list(account_id: str, entry: int, stage: int) -> list:
    goals = (data.STAGES.get(stage) or {}).get("star_conditions", [])
    earned = set(state_store.get_material_point_stars(account_id, entry)) if account_id else set()
    return [{"condition_id": number, "is_finish": number in earned} for number in range(1, len(goals) + 1)]


# How many stars the account has earned on the stage with list number `entry`.
def stars_earned(account_id: str, entry: int) -> int:
    return len(state_store.get_material_point_stars(account_id, entry)) if account_id else 0


# Whether the stage with list number `entry` is still locked: the stage before it needs its first star(s) first.
def is_locked(account_id: str, entry: int) -> bool:
    row = data.UNLOCK.get(entry)
    if not row or not row["open_episode"]:
        return False
    return stars_earned(account_id, data.ID_BY_STAGE[row["open_episode"]]) < row["open_star"]


# Whether the stage with list number `entry` may be swept: it needs all its stars, as the game's sweep condition says.
def can_sweep(account_id: str, entry: int) -> bool:
    return stars_earned(account_id, entry) >= data.UNLOCK.get(entry, {}).get("sweep_stars", data.DEFAULT_SWEEP_STARS)


# The (list number, stage) of the stages that open when `stage` gets stars.
def stages_opened_by(stage: int) -> list:
    return [(entry["id"], entry["episode_id"]) for entry in data.CATALOG
            if data.UNLOCK.get(entry["id"], {}).get("open_episode") == stage]


# One stage as the stage list shows it: locked until the one before it has a star, with its stars, sweepable once it
# has all of them. "first_reward" is true while the first-clear reward is still to come, as the game reads it.
def stage_entry(account_id: str, entry: int, stage: int) -> dict:
    return {"is_lock": is_locked(account_id, entry), "first_reward": first_clear_due(account_id, stage),
            "condition_list": star_list(account_id, entry, stage), "red_status": False,
            "can_sweep": can_sweep(account_id, entry), "index": entry}


# The stage a sweep request names: itself if the fight cost table lists it, else the stage with that list number, or 0.
def sweep_stage(requested: int, fight_costs: dict) -> int:
    if int(requested or 0) in fight_costs:
        return requested
    return next((entry["episode_id"] for entry in data.CATALOG if entry["id"] == requested), 0)
