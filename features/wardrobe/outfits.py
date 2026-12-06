# Which outfits an account owns: character outfits, weapon skins and home-screen skins.

from typing import Optional
import os

import state_store
import gamedata

# The outfit tables, taken from the game's own config.
_DATA = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "outfits.json"))
# Kind of outfit ("buddy", "weapon" or "scene") -> the lowest and highest item id of it, the way the game tells them apart.
RANGES = {k: (lo, hi) for k, (lo, hi) in _DATA["ranges"].items()}
# Character id -> level -> the awards of that affection level; the entry "0" is the default for the rest.
_AFFECTION = _DATA["affection"]


# The outfits every account owns: Celestial Orchid of Zero.
# Nothing in the game config grants it; it was probably a pre-registration bonus, as the project owner said.
GIVEN_TO_ALL = (3003001,)


# The kind of outfit that the item `item_id` is ("buddy", "weapon" or "scene"), or None when it is not an outfit.
def kind(item_id: int) -> Optional[str]:
    for name, (lo, hi) in RANGES.items():
        if lo <= int(item_id) <= hi:
            return name
    return None


# Whether the item `item_id` is an outfit of any kind.
def is_outfit(item_id: int) -> bool:
    return kind(item_id) is not None


# Whether the account in `profile` is a test account, which owns every character outfit and weapon skin.
def owns_wardrobe(profile: dict) -> bool:
    return bool((profile or {}).get("gm_roster"))


# The outfits of the character `record` that the account in `profile` owns, its default one first.
# A test account owns all of them; any other account owns its saved ones and those given to all.
def buddy_outfits(profile: dict, record: dict) -> list:
    base = record["fashion_id"]
    every = list(record.get("all_fashions") or [base])
    if owns_wardrobe(profile):
        return every or [base]
    owned = set((profile or {}).get("owned_fashion_ids") or []) | set(GIVEN_TO_ALL)
    return [base] + [f for f in every if f != base and f in owned]


# The outfit the character `record` wears: the one the account chose when it owns it, else the default.
def worn_buddy_outfit(profile, record: dict):
    worn = ((profile or {}).get("worn_fashions") or {}).get(str(record["id"]))
    return worn if worn in buddy_outfits(profile, record) else record["fashion_id"]


# The outfits of the character `record` that the account `account_id` owns.
def owned_by_account(account_id: str, record: dict) -> list:
    return buddy_outfits(state_store.load_profile(account_id), record)


# The outfit the character `record` wears for the account `account_id`.
def worn_by_account(account_id: str, record: dict) -> int:
    return worn_buddy_outfit(state_store.load_profile(account_id), record)


# The weapon skin that test accounts have to buy like everyone else: Starsea Bubble.
GM_WARDROBE_EXCLUDES = (50012601,)


# Whether the account in `profile` owns the weapon skin `fashion_id`, bought or as a test account.
def owns_weapon_skin(profile, fashion_id) -> bool:
    if fashion_id in ((profile or {}).get("owned_fashion_ids") or []):
        return True
    return owns_wardrobe(profile) and fashion_id not in GM_WARDROBE_EXCLUDES


# The awards of affection level `level` of the character `buddy_id`, or of the default table when it has none.
def affection_awards(buddy_id: int, level: int) -> list:
    table = _AFFECTION.get(str(buddy_id)) or _AFFECTION["0"]
    return table.get(str(level), [])
