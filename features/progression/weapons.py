# Weapon upgrades, synchronizing, salvaging and reforging. A weapon is one owned copy, known by its uuid.

import math
from typing import Optional

import state_store
from core import item_ids
from features.progression import data, levels


# A weapon's quality from the catalog.
def quality_of(weapon: dict, catalog: dict) -> int:
    return catalog.get(weapon["weapon_id"], {}).get("quality", data.DEFAULT_QUALITY)


# Spends experience books on a weapon.
# Returns None for an unknown weapon, and then no books are used: the weapon is looked up first (they used to go anyway).
def upgrade(account_id: str, uuid, cost: list) -> Optional[dict]:
    weapon = state_store.get_instance(account_id, uuid)
    if weapon is None:
        return None
    gained = levels.use_books(account_id, cost, data.WEAPON_BOOKS)
    cap = data.LEVEL_CAPS.get(weapon["break_lv"], data.DEFAULT_LEVEL_CAP)
    level, kept = levels.gain(weapon["lv"], weapon["exp"] + gained, cap, data.WEAPON_LEVEL_EXP)
    state_store.update_instance(account_id, uuid, lv=level, exp=kept)
    return {"old_level": weapon["lv"], "level": level, "gained": gained, "kept": kept, "break_lv": weapon["break_lv"],
            "cap": cap}


# Each weapon breakthrough's cost, by the breakthrough it starts from.
def _break_tiers() -> dict:
    return {tier["break_lv"]: tier for tier in data.COSTS.get("equip_break_curve", {}).get("tiers", [])}


# Breaks a weapon through, raising its level to the old cap. Returns (why refused or None, what happened).
def breakthrough(account_id: str, uuid, weapon: dict, catalog: dict) -> tuple[Optional[str], dict]:
    quality = quality_of(weapon, catalog)
    maximum = data.WEAPON_MAX_BREAK.get(quality, data.DEFAULT_MAX_BREAK)
    if weapon["break_lv"] >= maximum:
        return f"already at max break_lv={weapon['break_lv']}", {}
    tier = _break_tiers().get(weapon["break_lv"])
    if tier is None:
        return f"no cost data for break_lv={weapon['break_lv'] + 1}", {}
    coins = state_store.get_res_amounts(account_id).get(data.COIN_ITEM, 0)
    have = state_store.get_bag_items(account_id).get(tier["item_id"], {}).get("count", 0)
    if coins < tier["coin"] or have < tier["item_count"]:
        return f"insufficient materials (coin {coins}/{tier['coin']}, item{tier['item_id']} {have}/{tier['item_count']})", {}
    state_store.add_res_amount(account_id, data.COIN_ITEM, -tier["coin"])
    state_store.consume_bag_item(account_id, tier["item_id"], tier["item_count"])
    new_break = weapon["break_lv"] + 1
    floor = data.LEVEL_CAPS.get(new_break - 1, 0)
    level = max(weapon["lv"], floor)
    state_store.update_instance(account_id, uuid, break_lv=new_break, lv=level)
    return None, {"quality": quality, "break_lv": new_break, "cap": maximum, "level": level, "item": tier["item_id"],
                  "spent": f"coin={tier['coin']} item{tier['item_id']}x{tier['item_count']}"}


# The synchronization item of a quality (a currency), or None if that quality only takes copies.
def sync_item(quality: int) -> Optional[int]:
    return data.COSTS.get("equip_sync_item_by_quality", {}).get(str(quality))


# Pays synchronization items. Returns False, taking nothing, if there are too few.
def _pay_sync_items(account_id: str, item_id: int, count: int) -> bool:
    if state_store.get_res_amounts(account_id).get(item_id, 0) < count:
        return False
    state_store.add_res_amount(account_id, item_id, -count)
    return True


# Synchronizes a weapon using up one other copy and/or synchronization items. A copy adds its own synchronization.
# With nothing paid it still gains one, and the copy may be any weapon, even itself or a locked one (on the list of bugs to fix).
def synchronize(account_id: str, uuid, weapon: dict, copy_uuid: Optional[int], item_count: int, catalog: dict) -> tuple:
    copy = state_store.get_instance(account_id, copy_uuid) if copy_uuid is not None else None
    quality = quality_of(weapon, catalog)
    maximum = data.WEAPON_MAX_SYNC.get(quality, data.DEFAULT_MAX_SYNC)
    item_id = sync_item(quality)
    if item_id and item_count and not _pay_sync_items(account_id, item_id, item_count):
        return f"insufficient item {item_id}x{item_count}", {}
    gained = (copy["advance"] if copy else 0) + (item_count if item_id else 0)
    if gained <= 0:
        gained = 1
    level = min(weapon["advance"] + gained, maximum)
    state_store.update_instance(account_id, uuid, advance=level)
    deleted = (state_store.delete_instance(account_id, copy_uuid, bypass_lock=True)
               if copy_uuid is not None else False)
    return None, {"quality": quality, "level": level, "cap": maximum, "gained": gained, "deleted": deleted,
                  "paid_item": item_id if (item_id and item_count) else None}


# The same with several copies at once; an unknown copy still counts one.
def synchronize_many(account_id: str, uuid, weapon: dict, copy_uuids: list, item_count: int, catalog: dict) -> tuple:
    copies = {u: state_store.get_instance(account_id, u) for u in copy_uuids}
    gained = sum((copies[u]["advance"] if copies[u] else 1) for u in copy_uuids)
    quality = quality_of(weapon, catalog)
    maximum = data.WEAPON_MAX_SYNC.get(quality, data.DEFAULT_MAX_SYNC)
    item_id = sync_item(quality)
    if item_id and item_count and not _pay_sync_items(account_id, item_id, item_count):
        return f"insufficient item {item_id}x{item_count}", {}
    gained += (item_count or 0) if item_id else 0
    level = min(weapon["advance"] + gained, maximum)
    state_store.update_instance(account_id, uuid, advance=level)
    deleted = [u for u in copy_uuids if state_store.delete_instance(account_id, u, bypass_lock=True)]
    return None, {"quality": quality, "level": level, "cap": maximum, "gained": gained, "deleted": deleted,
                  "paid_item": item_id if (item_id and item_count) else None}


# Refunds

# (coins, {item: count}) spent breaking a weapon through to `break_lv`.
def break_costs(break_lv: int) -> tuple[int, dict]:
    tiers = _break_tiers()
    coins, items = 0, {}
    for reached in range(2, break_lv + 1):
        tier = tiers.get(reached - 1)
        if tier:
            coins += tier["coin"]
            items[tier["item_id"]] = items.get(tier["item_id"], 0) + tier["item_count"]
    return coins, items


# (coins, experience) spent levelling a weapon to `level` at breakthrough `break_lv`.
def level_costs(break_lv: int, level: int) -> tuple[int, int]:
    first = 1
    coins = experience = 0
    for stage in range(1, break_lv + 1):
        last = data.LEVEL_CAPS.get(stage, first - 1) if stage < break_lv else level
        for step in range(first, last + 1):
            coins += data.WEAPON_LEVEL_COINS.get(step, 0)
            experience += data.WEAPON_LEVEL_EXP.get(step, 0)
        first = last + 1
    return coins, experience


# Adds to `refund` the weapon books worth `experience`, biggest first; a remainder gets one more small book.
def add_books(experience: int, refund: dict) -> None:
    books = sorted(data.WEAPON_BOOKS.items(), key=lambda book: -book[1])
    if not books or experience <= 0:
        return
    smallest = books[-1][0]
    for item_id, value in books:
        count = experience // value
        if count > 0:
            experience -= count * value
            refund[item_id] = refund.get(item_id, 0) + count
    if experience > 0:
        refund[smallest] = refund.get(smallest, 0) + 1


# A share of a cost, rounded up; shares are in ten thousandths.
def _share(amount: int, share: int) -> int:
    return math.ceil(amount * share / data.PERCENT_SCALE)


# The experience a weapon's levels and its unspent experience took; unspent experience does not count at the cap.
def _experience_spent(weapon: dict) -> tuple[int, int]:
    coins, experience = level_costs(weapon["break_lv"], weapon["lv"])
    if weapon["lv"] < data.LEVEL_CAPS.get(weapon["break_lv"], data.DEFAULT_LEVEL_CAP):
        experience += weapon["exp"]
    return coins, experience


# What reforging a weapon back to level 1 gives back, by the privilege's shares.
def reforge_refund(weapon: dict, privilege: dict) -> dict:
    coins, experience = _experience_spent(weapon)
    refund: dict = {}
    add_books(_share(experience, privilege["exp_rebate_pct"]), refund)
    if weapon["break_lv"] > 1:
        break_coins, items = break_costs(weapon["break_lv"])
        coins += break_coins
        for item_id, count in items.items():
            refund[item_id] = refund.get(item_id, 0) + _share(count, privilege["break_rebate_pct"])
    refund[data.COIN_ITEM] = refund.get(data.COIN_ITEM, 0) + _share(coins, privilege["gold_rebate_pct"])
    return refund


# Gives refund items.
def give(account_id: str, refund: dict) -> None:
    for item_id, count in refund.items():
        if count > 0:
            item_ids.add_screen_reward(state_store, account_id, item_id, count)


# What salvaging these `weapons` (their saved data) gives back with the privilege.
# Their experience is pooled into books at the end.
def salvage_refund(weapons: list, privilege: dict) -> dict:
    refund, experience = {}, 0
    for weapon in weapons:
        coins, spent = _experience_spent(weapon)
        experience += spent
        if weapon["break_lv"] > 1:
            break_coins, items = break_costs(weapon["break_lv"])
            refund[data.COIN_ITEM] = refund.get(data.COIN_ITEM, 0) + _share(break_coins, privilege["gold_rebate_pct"])
            for item_id, count in items.items():
                refund[item_id] = refund.get(item_id, 0) + _share(count, privilege["break_rebate_pct"])
        refund[data.COIN_ITEM] = refund.get(data.COIN_ITEM, 0) + _share(coins, privilege["gold_rebate_pct"])
    add_books(_share(experience, privilege["exp_rebate_pct"]), refund)
    return refund


# Salvages weapons: with the privilege (`privilege` given) their costs are refunded.
# Locked and equipped weapons stay, and are not refunded.
# They used to be refunded again and again, which gave unlimited coins and materials.
# A weapon is read before it is deleted, because the refund depends on its levels.
# Returns (refund, deleted uuids).
def salvage(account_id: str, uuids: list, privilege: Optional[dict]) -> tuple[dict, list]:
    deleted, gone = [], []
    for uuid in uuids:
        weapon = state_store.get_instance(account_id, uuid)
        if weapon is not None and state_store.delete_instance(account_id, uuid):
            deleted.append(uuid)
            gone.append(weapon)
    refund = salvage_refund(gone, privilege) if privilege is not None else {}
    give(account_id, refund)
    return refund, deleted


# Reforges a weapon: back to level 1 with no breakthrough, refunded; synchronization stays. Returns the refund.
def reforge(account_id: str, uuid, weapon: dict, privilege: dict) -> dict:
    refund = reforge_refund(weapon, privilege)
    give(account_id, refund)
    state_store.update_instance(account_id, uuid, lv=1, break_lv=1, exp=0)
    return refund
