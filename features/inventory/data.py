# Bag sizes and the item ids the inventory treats specially.

import os
from typing import Optional

import gamedata

CAPACITY_PATH = os.path.join(gamedata.DATA_DIR, "bag_capacity.json")    # each bag's item ids and slots

try:
    # Each bag: the item ids it holds ("id_begin" to "id_end"), its item type and how many slots it has.
    BAGS = gamedata.read_json(CAPACITY_PATH)["types"]
except (OSError, ValueError):
    BAGS = []    # without the table, no bag is ever full

STACK_PATH = os.path.join(gamedata.DATA_DIR, "item_stack_sizes.json")    # the items whose stacks are small
# The stack size most items have, which the game's item table gives as HeapCount: a count above it takes another slot.
DEFAULT_STACK = 999999

try:
    # Item id -> its stack size, for the items with a smaller one than the default (a few at 999, 9999 or 1).
    STACK_SIZES = {int(item): size for item, size in gamedata.read_json(STACK_PATH)["sizes"].items()}
except (OSError, ValueError, KeyError):
    STACK_SIZES = {}    # without the table every item has the default stack size

# Currencies every account shows at these amounts until saved ones replace them: item 4, Clarity (stamina), at 4999, the most the game's
# item table lets it hold (MaxCount). The server never takes Clarity, so this is what a stage's Clarity check in the game sees: a sweep of 99
# times costs 99 x 20, which 999 did not cover (it stopped at 49 times).
SHOWN_CURRENCIES = {4: 4999}
CLARITY_ITEM = 4        # Clarity, whose session bonus from the daily privilege is shown on top
SEAL_OF_FATE = 28       # a currency whose spending the battle pass counts
ITEM_BAG = 2            # the game's number for the ordinary item bag
AVATAR_BAG = 11         # the game's number for the avatar bag
AVATARS = gamedata.table("avatar_item_ids")    # every avatar; an account has the ones its characters unlock (see rules.unlocked_avatars)
AVATAR_UUID_BASE = 11_000_000    # avatars' bag entry ids start after this, clear of other entries
# Avatar item id -> the character it shows (tools/gen_avatar_buddies.py); the other avatars show no character.
AVATAR_BUDDIES = {int(avatar): buddy for avatar, buddy in (gamedata.read_data_or_warn(
    "avatar_buddies.json", "every avatar will be unlocked") or {}).get("avatars", {}).items()}
# The game's developer placeholder items, named "Don't put items in" (tools/gen_placeholder_items.py). No account may hold them.
PLACEHOLDERS = frozenset((gamedata.read_data_or_warn("placeholder_items.json", "placeholder items will be given to accounts")
                          or {}).get("items", []))
# The experience books for characters and weapons; every account starts with 30 of each for the tutorials.
# The placeholder entries of the game's book range (1000, 1004, 1005 and 1009) are not real books and are left out.
CHARACTER_BOOKS = [book for book in (1000, 1001, 1002, 1003, 1004) if book not in PLACEHOLDERS]
WEAPON_BOOKS = [book for book in (1005, 1006, 1007, 1008, 1009) if book not in PLACEHOLDERS]    # the weapon experience books
STARTER_BOOKS = 30    # how many of each book an account starts with
PICTURE_ACHIEVEMENTS = {1146}    # the achievement condition counting picture frame pictures


# How many items fit in one slot of the bag for the item `item_id`.
def stack_size(item_id: int) -> int:
    return STACK_SIZES.get(item_id, DEFAULT_STACK)


# How many slots `count` of the item `item_id` take: as many full stacks as it makes, plus one for a part stack.
def slots_taken(item_id: int, count: int) -> int:
    return -(-count // stack_size(item_id)) if count > 0 else 0


# The bag an item belongs to, or None for items no bag limits.
def bag_for(item_id: int) -> Optional[dict]:
    for bag in BAGS:
        if bag["id_begin"] <= item_id <= bag["id_end"]:
            return bag
    return None
