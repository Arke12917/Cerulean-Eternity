# The combine recipes and affection tables, combining materials and giving gifts.

from typing import Callable, Optional

import gamedata
import state_store
from core import item_ids


# Recipe id -> its materials, how many of each, and what it makes.
RECIPES = {int(recipe_id): recipe for recipe_id, recipe in (gamedata.read_data_or_warn(
    "item_combine.json", "item-combine (Workshop + bag synthesis) recipes will be empty") or {}).items()}
_FAVOR = gamedata.read_data_or_warn("favor_system.json", "buddy favor/gift system will be inert") or {}    # the affection tables
# Each affection level's experience to the next one.
AFFECTION_LEVELS = _FAVOR.get("levels", [])
# Gift item id -> the affection experience it gives.
GIFT_VALUES = {int(item): value for item, value in _FAVOR.get("item_favor_value", {}).items()}
# Gift item id -> the character who favours it and what it gives them instead.
FAVOURITE_GIFTS = {int(item): row for item, row in _FAVOR.get("favorite_gift", {}).items()}
_CRATE_DATA = gamedata.read_data_or_warn("item_use.json", "crates (supply boxes) will give nothing") or {}    # tools/gen_item_use.py
# Crate item id -> {"mode": "select" or "all", "group": its award group, "max_use": most opened in one use, 0 for no limit}.
CRATES = {int(item): row for item, row in _CRATE_DATA.get("crates", {}).items()}
# Award id -> (item it gives, how many); the game's award table.
AWARDS = {int(award): (row["item"], row["num"]) for award, row in _CRATE_DATA.get("awards", {}).items()}
# Award group id -> the award ids in it; the game's award_group table.
GROUPS = {int(group): members for group, members in _CRATE_DATA.get("groups", {}).items()}
# The crate mode in which the player picks one award per crate; the other mode ("all") gives the whole group
# (the game's item subtypes "treasure_chest_select" and "award_item").
SELECT_MODE = "select"


# Combining

# The building type of the Workshop; its level replaces recipes with cheaper ones (the game's building.building_combine).
COMBINE_BUILDING = 5
# The most recipes one combine plan may visit; the game's own window stops its search at the same number.
MAX_PLAN_STEPS = 1000
_LINKS = gamedata.read_data_or_warn(
    "item_combine_links.json", "combine chains and Workshop recipe replacements will be empty") or {}    # tools/gen_combine_links.lua
# Item id -> the recipes that make it; a missing material is crafted through them (the game's item.item_combine_alias).
ALIASES = {int(item): list(recipes) for item, recipes in _LINKS.get("aliases", {}).items()}
# Recipe id -> {Workshop level -> the recipe that replaces it at that level} (the game's building.building_combine).
REPLACEMENTS = {int(recipe): {int(level): int(new) for level, new in levels.items()}
                for recipe, levels in _LINKS.get("replacements", {}).items()}


# How many of `item_id` the account holds: a currency from the amounts, anything else from the bag.
def _owned(account_id: str, item_id: int) -> int:
    if item_id <= item_ids.LAST_CURRENCY_ID:
        return state_store.get_res_amounts(account_id).get(item_id, 0)
    return state_store.get_bag_items(account_id).get(item_id, {}).get("count", 0)


# The Workshop's level, 0 when it is not built.
def combine_level(account_id: str) -> int:
    return state_store.get_building_levels(account_id).get(COMBINE_BUILDING, 0)


# The recipe the game uses in place of `recipe_id` at the Workshop level `level` (the recipe itself below level 2).
def recipe_at_level(recipe_id: int, level: int) -> int:
    return REPLACEMENTS.get(recipe_id, {}).get(level, recipe_id)


# Adds the crafts that `times` of `recipe_id` need to `steps` (recipe id -> times), lower tiers first: a material the account
# holds too little of is crafted through its alias recipes, as the game's combine window plans it. `budget` counts the visits left.
def _add_crafts(owned: Callable, recipe_id: int, times: int, level: int, steps: dict, budget: list) -> None:
    budget[0] -= 1
    recipe_id = recipe_at_level(recipe_id, level)
    recipe = RECIPES.get(recipe_id)
    if budget[0] < 0 or recipe is None:
        return
    for item_id, each in zip(recipe.get("Material") or [], recipe.get("Num") or []):
        missing = each * times - owned(item_id)
        for sub_id in ALIASES.get(item_id, []) if missing > 0 else []:
            sub = RECIPES.get(recipe_at_level(sub_id, level))
            if sub is not None:
                _add_crafts(owned, sub_id, -(-missing // max(1, int(sub.get("Count", 1)))), level, steps, budget)
    steps[recipe_id] = steps.get(recipe_id, 0) + times


# The crafts {recipe id: times} that `times` of `recipe_id` take, in the order to do them (the wanted item last).
def plan_crafts(account_id: str, recipe_id: int, times: int) -> dict:
    steps: dict = {}
    _add_crafts(lambda item: _owned(account_id, item), recipe_id, times, combine_level(account_id), steps, [MAX_PLAN_STEPS])
    return steps


# Does the crafts in order on made-up holdings. Returns ((item, needed, owned) of the first material a craft lacks or None,
# the holdings at the start, the holdings at the end), each by item id and only for the items involved.
def _run_crafts(account_id: str, steps: dict) -> tuple[Optional[tuple], dict, dict]:
    start: dict = {}
    held: dict = {}

    def have(item_id: int) -> int:
        if item_id not in held:
            start[item_id] = held[item_id] = _owned(account_id, item_id)
        return held[item_id]

    for recipe_id, times in steps.items():
        recipe = RECIPES[recipe_id]
        for item_id, each in zip(recipe.get("Material") or [], recipe.get("Num") or []):
            if have(item_id) < each * times:
                return (item_id, each * times, held[item_id]), start, held
            held[item_id] -= each * times
        held[recipe["TargetId"]] = have(recipe["TargetId"]) + int(recipe.get("Count", 1)) * times
    return None, start, held


# (item, needed, owned) of the first material there is too little of for the crafts, or None.
def shortfall(account_id: str, steps: dict) -> Optional[tuple]:
    return _run_crafts(account_id, steps)[0]


# Takes what the crafts use up and returns ([(item, count)] the account gains, the ids of the items that were used up).
# The caller gives the gains. Lower tiers made for a later craft are used up in the same call, so they never show.
def use_materials(account_id: str, steps: dict) -> tuple[list, list]:
    _short, start, held = _run_crafts(account_id, steps)
    gains, taken = [], []
    for item_id, count in held.items():
        change = count - start[item_id]
        if change > 0:
            gains.append((item_id, change))
        elif change < 0:
            taken.append(item_id)
            if item_id <= item_ids.LAST_CURRENCY_ID:
                state_store.add_res_amount(account_id, item_id, change)
            else:
                state_store.consume_bag_item(account_id, item_id, -change)
    return gains, taken


# Using items

# Splits a use request into ({gift: count}, the character the gifts are for, {other item: count}, [(crate, count, pick)]).
# Entries name bag entries by uuid; unknown ones are skipped. All gifts go to the character of the last gift entry.
# A crate entry's pick is the award the player chose (0 for a crate that gives everything).
def split_items(account_id: str, entries: list) -> tuple[dict, object, dict, list]:
    gifts, others, character, crates = {}, {}, None, []
    for entry in entries:
        item_id = state_store.get_bag_item_id_by_uuid(account_id, entry.get("uuid"))
        if item_id is None:
            continue
        count = entry.get("count") or 0
        if item_id in GIFT_VALUES:
            character = entry.get("param")
            gifts[item_id] = gifts.get(item_id, 0) + count
        elif item_id in CRATES:
            crates.append((item_id, count, entry.get("param") or 0))
        else:
            others[item_id] = others.get(item_id, 0) + count
    return gifts, character, others, crates


# Opens crates: [(crate item, count, pick)] -> the rewards [(item, count)], or None if nothing may be opened.
# All is checked before anything is used up: a crate kind must be held in full, every pick must be in its crate's group
# and one use may not open more than the crate's own limit (the game's own selection screen enforces the same two limits).
def open_crates(account_id: str, crates: list) -> Optional[list]:
    opened: dict[int, int] = {}
    rewards: dict[int, int] = {}
    for crate_id, count, pick in crates:
        crate = CRATES[crate_id]
        members = GROUPS.get(crate["group"], [])
        chosen = [pick] if crate["mode"] == SELECT_MODE else members
        if count <= 0 or not chosen or any(award not in members or award not in AWARDS for award in chosen):
            return None
        opened[crate_id] = opened.get(crate_id, 0) + count
        for award in chosen:
            item_id, number = AWARDS[award]
            rewards[item_id] = rewards.get(item_id, 0) + number * count
    held = state_store.get_bag_items(account_id)
    if any(count > (held.get(crate_id) or {}).get("count", 0) or (CRATES[crate_id]["max_use"] and count > CRATES[crate_id]["max_use"])
           for crate_id, count in opened.items()):
        return None
    for crate_id, count in opened.items():
        state_store.consume_bag_item(account_id, crate_id, count)
    return [(item_id, number) for item_id, number in rewards.items() if number > 0]


# Uses up other items if there is enough of all of them. Returns (item, needed, owned) of the first short one, or None.
def use_up(account_id: str, items: dict) -> Optional[tuple]:
    for item_id, count in items.items():
        owned = state_store.get_bag_items(account_id).get(item_id, {}).get("count", 0)
        if count < 0 or owned < count:
            return item_id, count, owned
    for item_id, count in items.items():
        state_store.consume_bag_item(account_id, item_id, count)
    return None


# The affection experience gifts give a character; a favourite gift gives that character more.
def gift_experience(gifts: dict, character: int) -> int:
    total = 0
    for item_id, count in gifts.items():
        favourite = FAVOURITE_GIFTS.get(item_id)
        value = (favourite["repeat_favor"] if favourite and favourite["buddy_id"] == character
                 else GIFT_VALUES.get(item_id, 0))
        total += value * count
    return total


# (level, experience) after adding affection experience; the top level keeps none.
def add_affection(level: int, experience: int, added: int) -> tuple[int, int]:
    top = len(AFFECTION_LEVELS)
    experience += added
    while level < top:
        needed = AFFECTION_LEVELS[level - 1]["exp_to_next"]
        if needed <= 0 or experience < needed:
            break
        experience -= needed
        level += 1
    return level, experience if level < top else 0


# Gives gifts to a character.
# Every kind must be there in full before any is used up, so a short kind costs nothing.
# The kinds before a short one used to be used up for nothing.
# Returns None if short, else (experience, old level, new level, new experience).
def give_gifts(account_id: str, character: int, gifts: dict) -> Optional[tuple]:
    held = state_store.get_bag_items(account_id)
    if any(count <= 0 or (held.get(item_id) or {}).get("count", 0) < count for item_id, count in gifts.items()):
        return None
    for item_id, count in gifts.items():
        state_store.consume_bag_item(account_id, item_id, count)
    added = gift_experience(gifts, character)
    favor = state_store.get_buddy_favor(account_id, character)
    old_level = favor["favor_lv"]
    level, experience = add_affection(old_level, favor["favor_exp"], added)
    state_store.set_buddy_favor(account_id, character, level, experience, favor["favor_item_already_exp"] + added,
                                favor["gained_favor_award_level"])
    return added, old_level, level, experience
