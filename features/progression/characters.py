# Character upgrades. Each returns (why refused or None, what happened).

from typing import Optional

from features.wardrobe import outfits
import state_store
from features.progression import data, levels


# Spends experience books on a character. Never refused; the books are used even at the level cap.
def upgrade(account_id: str, character, cost: list) -> dict:
    gained = levels.use_books(account_id, cost, data.CHARACTER_BOOKS)
    progress = state_store.get_buddy_progress(account_id, character)
    cap = data.LEVEL_CAPS.get(progress["break_lv"], data.DEFAULT_LEVEL_CAP)
    new_level, kept = levels.gain(progress["lv"], progress["exp"] + gained, cap, data.CHARACTER_LEVEL_EXP)
    state_store.update_buddy_progress(account_id, character, lv=new_level, exp=kept)
    return {"old_level": progress["lv"], "level": new_level, "gained": gained, "kept": kept,
            "break_lv": progress["break_lv"], "cap": cap}


# The elemental material of a breakthrough tier: each character has its own, five apart per tier. None if unknown.
def _element_item(character: int, tier: int) -> Optional[int]:
    first = data.COSTS.get("buddy_elemental_item_tier1", {}).get(str(character))
    return first + 5 * (tier - 1) if first is not None else None


# Breaks a character through to the next level cap, raising its level to the old cap.
def breakthrough(account_id: str, character) -> tuple[Optional[str], dict]:
    progress = state_store.get_buddy_progress(account_id, character)
    old_break = progress["break_lv"]
    curve = data.COSTS.get("buddy_break_curve", {})
    tier = {t["break_lv"]: t for t in curve.get("tiers", [])}.get(old_break)
    if old_break >= curve.get("max_break_lv", 6) or tier is None:
        return f"already at max break_lv={old_break}", {}
    element = _element_item(character, tier["elem_tier"])
    coins = state_store.get_res_amounts(account_id).get(data.COIN_ITEM, 0)
    bag = state_store.get_bag_items(account_id)
    have_tier = bag.get(tier["tier_item_id"], {}).get("count", 0)
    have_element = bag.get(element, {}).get("count", 0) if element else 0
    short = coins < tier["coin"] or have_tier < tier["tier_item_count"] or (element and have_element < tier["elem_item_count"])
    if short:
        return (f"insufficient materials (coin {coins}/{tier['coin']}, item{tier['tier_item_id']} "
                f"{have_tier}/{tier['tier_item_count']}, elem{element} {have_element}/{tier['elem_item_count']})"), {}
    state_store.add_res_amount(account_id, data.COIN_ITEM, -tier["coin"])
    state_store.consume_bag_item(account_id, tier["tier_item_id"], tier["tier_item_count"])
    if element:
        state_store.consume_bag_item(account_id, element, tier["elem_item_count"])
    new_break = old_break + 1
    floor = data.LEVEL_CAPS.get(new_break - 1, 0)
    level = max(progress["lv"], floor)
    state_store.update_buddy_progress(account_id, character, break_lv=new_break, lv=level)
    spent = f"coin={tier['coin']} item{tier['tier_item_id']}x{tier['tier_item_count']} elem{element}x{tier['elem_item_count']}"
    return None, {"old_break": old_break, "break_lv": new_break, "old_level": progress["lv"], "level": level,
                  "items": [tier["tier_item_id"], element], "spent": spent}


# Raises a character's potential with one of its potential items.
# Returns (refusal, whether the game is told "refused" rather than nothing, what happened).
def raise_potential(account_id: str, character) -> tuple[Optional[str], bool, dict]:
    progress = state_store.get_buddy_progress(account_id, character)
    curve = data.COSTS.get("buddy_advance_curve", {})
    maximum, count = curve.get("max_lv", 7), curve.get("cost_count_per_level", 1)
    if progress["advance"] >= maximum:
        return f"already at max advance={progress['advance']}", False, {}
    item = data.POTENTIAL_ITEMS.get(character)
    if item is None or not state_store.consume_bag_item(account_id, item, count):
        return f"insufficient item {item}", True, {}
    state_store.update_buddy_progress(account_id, character, advance=progress["advance"] + 1)
    return None, False, {"advance": progress["advance"] + 1, "item": item, "count": count, "cap": maximum}


# Raises a character's talent. It costs nothing but needs a breakthrough.
def raise_talent(account_id: str, character) -> tuple[Optional[str], int]:
    progress = state_store.get_buddy_progress(account_id, character)
    curve = data.COSTS.get("buddy_talent_curve", {})
    needed_break = curve.get("need_break_by_level", {}).get(str(progress["talent_lv"] + 1))
    if progress["talent_lv"] >= curve.get("max_lv", 5) or needed_break is None:
        return f"already at max talent_lv={progress['talent_lv']}", 0
    if progress["break_lv"] < needed_break:
        return f"break_lv={progress['break_lv']} < required {needed_break}", 0
    state_store.update_buddy_progress(account_id, character, talent_lv=progress["talent_lv"] + 1)
    return None, progress["talent_lv"] + 1


# Raises a skill by one level, by the game's own rule: the cost and the breakthrough needed are those of the row of the
# level the skill is at now (the old server charged the next level's row, so players with exactly the cost shown were refused).
# Levels from the trained maximum up come only from potential, and have no cost row. Returns (refusal, what was spent).
def raise_skill(account_id: str, character, skill) -> tuple[Optional[str], dict]:
    progress = state_store.get_skill_progress(account_id, character, skill)
    level = progress["lv"]
    row = data.SKILL_LEVELS.get(str(skill), {}).get(str(level))
    if row is None or level >= data.SKILL_MAX_TRAINED:
        return f"already at the trained maximum (level {level})", {}
    needed_break, cost = row
    break_lv = state_store.get_buddy_progress(account_id, character)["break_lv"]
    if break_lv < needed_break:
        return f"break_lv={break_lv} < required {needed_break} for level {level + 1}", {}
    coins = cost.get(str(data.COIN_ITEM), 0)
    balance = state_store.get_res_amounts(account_id).get(data.COIN_ITEM, 0)
    bag = state_store.get_bag_items(account_id)
    materials = {int(item): count for item, count in cost.items() if int(item) != data.COIN_ITEM}
    if balance < coins or any(bag.get(item, {}).get("count", 0) < count for item, count in materials.items()):
        return f"insufficient materials (coin {balance}/{coins}, items needed {materials})", {}
    state_store.add_res_amount(account_id, data.COIN_ITEM, -coins)
    for item, count in materials.items():
        state_store.consume_bag_item(account_id, item, count)
    state_store.update_skill_progress(account_id, character, skill, lv=level + 1)
    return None, {"level": level + 1, "cap": data.SKILL_MAX_TRAINED, "items": list(materials), "coins": coins, "spent": materials}


# Records that every reached affection level's rewards are claimed.
# Returns (the level claimed up to before, the level reached, {item: count} to give).
def claim_affection(account_id: str, character) -> tuple[int, int, dict]:
    favor = state_store.get_buddy_favor(account_id, character)
    claimed, reached = favor["gained_favor_award_level"], favor["favor_lv"]
    if reached <= claimed:
        return claimed, reached, {}
    rewards: dict = {}
    for level in range(claimed + 1, reached + 1):
        for item_id, count in outfits.affection_awards(character, level):
            rewards[item_id] = rewards.get(item_id, 0) + count
    state_store.set_buddy_favor(account_id, character, favor["favor_lv"], favor["favor_exp"],
                                favor["favor_item_already_exp"], reached)
    return claimed, reached, rewards
