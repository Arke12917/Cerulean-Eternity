# Building levels and upgrades, Trade Station production, Clarity recharge and the building tasks.

from typing import Callable, Optional

import state_store
from core import item_ids, task_states
from features.buildings import commissions, data

# Condition types an upgrade can require, in the game's condition numbers.
SEER_LEVEL_CONDITION = 1008        # cond_player_lv_reach
BUILDING_LEVEL_CONDITION = 1132    # cond_building_level
# The condition id that is always met.
NO_CONDITION = 0
# The Clarity capacity if the building's level has none listed.
DEFAULT_CLARITY_CAPACITY = 100


# The account's building levels, empty before login.
def levels_of(account_id: str) -> dict:
    return state_store.get_building_levels(account_id) if account_id else {}


# Whether a condition is met. `seer_level()` gives the player's level; `levels()` the building levels.
def condition_met(condition_id: int, seer_level: Callable, levels: Callable) -> bool:
    if condition_id == NO_CONDITION:
        return True
    condition = data.CONDITIONS.get(condition_id)
    if not condition:
        return False
    if condition["type"] == SEER_LEVEL_CONDITION:
        return seer_level() >= condition["value"]
    if condition["type"] == BUILDING_LEVEL_CONDITION:
        return levels().get(condition["param"], 0) >= condition["value"]
    return False


# Every met condition id.
def met_conditions(account_id: str, seer_level: Callable) -> set:
    levels = levels_of(account_id)
    return {condition_id for condition_id in data.CONDITIONS if condition_met(condition_id, seer_level, lambda: levels)}


# How much of an item the account has: a currency amount or a bag count.
def owned_amount(account_id: str, item_id: int) -> int:
    if item_id <= item_ids.LAST_CURRENCY_ID:
        return state_store.get_res_amounts(account_id).get(item_id, 0)
    return state_store.get_bag_items(account_id).get(item_id, {}).get("count", 0)


# The upgrade requirements and cost of a building level, or None.
def upgrade_row(building_type, level: int) -> Optional[dict]:
    return data.LEVELS.get(building_type, {}).get(level)


# Why the upgrade to the level in `row` is refused, or None.
def upgrade_refusal(account_id: str, row: dict, seer_level: Callable) -> Optional[str]:
    for condition_id in row.get("condition") or []:
        if not condition_met(condition_id, seer_level, lambda: levels_of(account_id)):
            return f"condition {condition_id} not satisfied"
    required_type = row.get("requires_building_type")
    if required_type is not None:
        level = levels_of(account_id).get(required_type, 0)
        if level < row["requires_building_level"]:
            return f"needs building {required_type} lv{row['requires_building_level']}, has lv{level}"
    cost_item, cost = row.get("cost_item"), row.get("cost_count")
    if cost_item:
        owned = owned_amount(account_id, cost_item)
        if owned < cost:
            return f"need {cost}x item {cost_item}, has {owned}"
    return None


# Pays an upgrade and saves the new level.
def upgrade(account_id: str, building_type, level: int, row: dict) -> None:
    cost_item, cost = row.get("cost_item"), row.get("cost_count")
    if cost_item:
        if cost_item <= item_ids.LAST_CURRENCY_ID:
            state_store.add_res_amount(account_id, cost_item, -cost)
        else:
            state_store.consume_bag_item(account_id, cost_item, cost)
    state_store.set_building_level(account_id, building_type, level)


# Trade Station

# Why a slot cannot produce a material at this Trade Station level: (silent refusal, logged reason).
def production_refusal(slot_id, material_id, level: int) -> tuple[bool, Optional[str]]:
    material = data.FACTORY_MATERIALS.get(material_id)
    if slot_id not in data.FACTORY_SLOTS or not material:    # slot unlock conditions are not checked (see the list)
        return True, None
    if level < material["building_level"]:
        return True, f"material {material_id} needs Factory lv{material['building_level']}, has lv{level}"
    return False, None


# What a slot has produced after `elapsed` seconds: whole production rounds, up to the material's capacity.
def produced(material: dict, elapsed: int) -> int:
    raw = int(elapsed / 60 * material["speed_unit"])                  # speed is per minute
    round_size = round(material["time_unit"] * material["speed_unit"])
    whole = raw - (raw % round_size) if round_size else raw
    return max(0, min(whole, material["capacity"]))


# Seconds a number of speed-ups skip.
def speedup_seconds(material: dict, count: int) -> int:
    return int(material.get("speed_up_duration", 1)) * commissions.SECONDS_PER_HOUR * int(count)


# Every slot as the game receives it.
def factory_entries(account_id: str) -> list:
    slots = state_store.get_factory_slots(account_id) if account_id else {}
    entries = []
    for slot_id in data.FACTORY_SLOTS:
        slot = slots.get(slot_id) or {}
        entries.append({"id": slot_id, "material_id": slot.get("material_id", 0),
                        "start_time": slot.get("start_time", 0), "fast_time_list": []})
    return entries


# Clarity

# Adds the Clarity recovered since the last time, up to the building's capacity (level 1's if not built).
# Returns (added, when the recovery was last counted to, capacity, Clarity before).
def recover_clarity(account_id: str, now: int) -> tuple[int, int, int, int]:
    previous = state_store.get_item_recover_last_time(account_id, data.CLARITY)
    if previous is None:
        previous = now
    level = levels_of(account_id).get(data.CLARITY_BUILDING, 0)
    capacity = data.CLARITY_CAPACITY.get(max(1, level), DEFAULT_CLARITY_CAPACITY)
    amount = state_store.get_res_amounts(account_id).get(data.CLARITY, 0)
    units = min(max(0, capacity - amount), (now - previous) // data.CLARITY_SECONDS)
    last = previous
    if units > 0:
        state_store.add_res_amount(account_id, data.CLARITY, int(units))
        last = previous + int(units) * data.CLARITY_SECONDS    # the part of a unit not yet recovered carries over
    state_store.set_item_recover_last_time(account_id, data.CLARITY, last)
    return units, last, capacity, amount


# Building tasks

# (done, progress) of a building task: commissions finished, a building level, or an item owned.
def task_progress(account_id: str, task: dict) -> tuple[bool, int]:
    kind = task["kind"]
    if kind == "adventure_complete":
        progress = commissions.finished_count(account_id, task["dispatch_type"])
    elif kind == "building_level":
        progress = levels_of(account_id).get(task["building_type"], 0)
    elif kind == "own_item":
        progress = owned_amount(account_id, task["item_id"])
    else:
        return False, 0
    return progress >= task["threshold"], progress


# Every building task as the game receives it.
def task_entries(account_id: str) -> list:
    if not data.TASKS or not account_id:
        return []
    claimed = state_store.get_building_tasks_claimed(account_id)
    entries = []
    for task_id, task in data.TASKS.items():
        done, progress = task_progress(account_id, task)
        if task_id in claimed:
            state = task_states.CLAIMED
        elif done:
            state = task_states.CLAIMABLE
        else:
            state = task_states.IN_PROGRESS
        entries.append({"id": task_id, "state": state, "progress": [{"id": task_id, "progress": progress}]})
    return entries


# Claims the finished tasks among `task_ids` and gives their items. Returns ({item: count}, claimed ids).
# An id listed twice is paid once: each claim is also remembered for the rest of the loop.
def claim_tasks(account_id: str, task_ids: list) -> tuple[dict, list]:
    totals, claimed = {}, []
    if not account_id or not data.TASKS:
        return totals, claimed
    already = set(state_store.get_building_tasks_claimed(account_id))
    for task_id in task_ids:
        task = data.TASKS.get(task_id)
        if not task or task_id in already:
            continue
        if not task_progress(account_id, task)[0]:
            continue
        for item_id, count in task.get("items", []):
            if item_id <= item_ids.LAST_CURRENCY_ID:
                state_store.add_res_amount(account_id, item_id, count)
            else:
                state_store.add_bag_item(account_id, item_id, count)
            totals[item_id] = totals.get(item_id, 0) + count
        state_store.mark_building_task_claimed(account_id, task_id)
        already.add(task_id)
        claimed.append(task_id)
    return totals, claimed
