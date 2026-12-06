# Currency amounts, bag entries and which items fit in the bags.

from features.wardrobe import outfits
import state_store
from core import item_ids
from features.inventory import data


# Every currency amount as shown: the saved ones over the shown ones, plus any Clarity bonus.
def currencies(account_id: str, clarity_bonus: int) -> dict:
    amounts = dict(data.SHOWN_CURRENCIES)
    amounts.update(state_store.get_res_amounts(account_id))
    if clarity_bonus:
        amounts[data.CLARITY_ITEM] = amounts.get(data.CLARITY_ITEM, 0) + clarity_bonus
    return amounts


# The avatars an account may use: those that show no character, those of a character no draw gives (nobody could unlock
# them), and those of a character the account owns. `obtainable` is the set of characters the draws can give.
def unlocked_avatars(account_id: str, obtainable: frozenset) -> list:
    return [avatar for avatar in data.AVATARS
            if data.AVATAR_BUDDIES.get(avatar) is None or data.AVATAR_BUDDIES[avatar] not in obtainable
            or state_store.is_buddy_owned(account_id, data.AVATAR_BUDDIES[avatar])]


# One bag entry as the game receives it, new as of `now` with no expiry and no "new" mark.
def bag_entry(item: int, uuid: int, count: int, now: int) -> dict:
    return {"id": item, "uuid": uuid, "count": count, "create_time": now, "not_tip": 1, "end_time": 0}


# The entries for changed items. A currency uses its item id as its entry id; missing bag items are left out.
def changed_entries(account_id: str, item_list: list, now: int) -> list:
    amounts, bag, entries = None, None, []
    for item in item_list:
        if item <= item_ids.LAST_CURRENCY_ID:
            amounts = state_store.get_res_amounts(account_id) if amounts is None else amounts
            entries.append(bag_entry(item, item, amounts.get(item, 0), now))
        else:
            bag = state_store.get_bag_items(account_id) if bag is None else bag
            row = bag.get(item)
            if row is not None:
                entries.append(bag_entry(item, row["uuid"], row["count"], now))
    return entries


# Whether an item takes no bag slot: nothing, outfits, and (unless a weapon) currencies, pictures and marks.
def _takes_no_slot(item: int, count: int, weapon: bool, pictures: set) -> bool:
    if count <= 0 or outfits.is_outfit(item):
        return True
    return not weapon and (item <= item_ids.LAST_CURRENCY_ID or item in pictures or item in item_ids.PUZZLE_IDS)


# How many of `count` new items of the kind `item_id` the bag has room for, given the `held` count and the free `slots`.
# Items go first into the stacks already started, then into free slots, each holding as many as the item's stack size.
def _room_for(item_id: int, count: int, held: int, slots: int) -> int:
    size = data.stack_size(item_id)
    started = data.slots_taken(item_id, held) * size - held
    return min(count, started + max(slots, 0) * size)


# Splits rewards into those the bags have room for and those that must be mailed, as two lists of (item, count).
# Each weapon takes a slot. Other items fill the stacks they already have, then take new slots as their stack size needs.
# A held item used to be looked up by text while the bag's keys are numbers, so it never counted as held.
# It was then mailed when the bag was full even though its stack had room.
def split_overflow(account_id: str, item_list: list, weapon_catalog: dict, pictures: set) -> tuple[list, list]:
    fit, over, used, held_items = [], [], {}, None
    for item_id, count in item_list:
        item_id, count = int(item_id), int(count)
        weapon = item_id in weapon_catalog
        if _takes_no_slot(item_id, count, weapon, pictures):
            fit.append((item_id, count))
            continue
        bag = data.bag_for(item_id)
        if bag is None:
            fit.append((item_id, count))
            continue
        kind = bag["award_type"]
        if kind not in used:    # slots already used in that bag
            if weapon:
                used[kind] = len(state_store.list_instances(account_id))
            else:
                held_items = state_store.get_bag_items(account_id) if held_items is None else held_items
                used[kind] = sum(data.slots_taken(int(item), row["count"]) for item, row in held_items.items()
                                 if (data.bag_for(int(item)) or {}).get("award_type") == kind)
        if weapon:
            taken = max(0, min(count, bag["max_grid"] - used[kind]))
            used[kind] += taken
            if taken:
                fit.append((item_id, taken))
            if taken < count:
                over.append((item_id, count - taken))
            continue
        held_items = state_store.get_bag_items(account_id) if held_items is None else held_items
        held = (held_items.get(item_id) or {}).get("count", 0)
        taken = _room_for(item_id, count, held, bag["max_grid"] - used[kind])
        if taken > 0:
            used[kind] += data.slots_taken(item_id, held + taken) - data.slots_taken(item_id, held)
            held_items[item_id] = {"count": held + taken}
            fit.append((item_id, taken))
        if taken < count:
            over.append((item_id, count - taken))
    return fit, over
