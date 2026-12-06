# The weapon outfit and picture frame tables, and the wardrobe values the game's tables do not give.

import os

import gamedata

# The table of weapon outfits.
SKINS_PATH = os.path.join(gamedata.DATA_DIR, "equip_fashion.json")
# The table of picture frame pictures and the story stages that give them.
PICTURES_PATH = os.path.join(gamedata.DATA_DIR, "chartlet_ids.json")


# {outfit id: weapon kind, character and whether it is hidden} from the weapon outfit table; empty if unreadable.
# Rows that are not numbers are skipped.
def _load_skins() -> dict:
    try:
        table = gamedata.read_json(SKINS_PATH)
    except Exception as error:
        print(f"[gate] WARNING: could not load {SKINS_PATH}: {error}")
        return {}
    skins = {}
    for skin_id, row in table.items():
        try:
            skins[int(skin_id)] = {"sub_type": int(row.get("sub_type", 0)), "buddy_id": int(row.get("buddy_id", 0)),
                                   "is_hide": bool(row.get("is_hide"))}
        except (ValueError, TypeError):
            continue
    return skins


# Every weapon outfit by id.
WEAPON_SKINS = _load_skins()
# Character id -> the one weapon outfit shown for it: its id and weapon kind.
SKIN_BY_CHARACTER = {row["buddy_id"]: {"id": skin_id, "sub_type": row["sub_type"]}
                     for skin_id, row in WEAPON_SKINS.items() if not row["is_hide"]}

try:
    _pictures = gamedata.read_json(PICTURES_PATH)["entries"]
    # Picture frame picture id -> the story stage whose clear gives it.
    PICTURE_STAGES = {int(p["id"]): int(p["node_id"]) for p in _pictures if p.get("wired") and p.get("node_id") is not None}
    # Pictures with no story stage yet. Nothing reads this list (on the list of unused things).
    UNLINKED_PICTURES = {int(p["id"]) for p in _pictures if not p.get("wired")}
    ALL_PICTURES = {int(p["id"]) for p in _pictures}    # every picture, which rewards may also give
except Exception as error:
    PICTURE_STAGES, UNLINKED_PICTURES, ALL_PICTURES = {}, set(), set()
    print(f"[gate] WARNING: could not load {PICTURES_PATH}: {error}; Decoration Picture Frame catalog will be empty")

# The hub backgrounds in the game's background table, which has only this one.
HUB_BACKGROUNDS = (50020001,)
# The hub screen character until the player places one: the first character in its default outfit.
# The position is the one the server has always sent; where it came from is not recorded.
DEFAULT_HUB_CHARACTER = {"buddy_id": 1001001, "fashion_id": 3001001, "px": 387.0001, "py": -14.99988, "scale": 1.0,
                         "is_break": False}
# Hub character fields saved when sent.
PLACEMENT_FIELDS = ("buddy_id", "fashion_id", "px", "py", "scale", "is_break")
# The endless mode tier and Echoes boss shown on the profile card.
# The game treats 0 as a real id and its profile screen crashes, so a pick of 0 (none) is removed, not saved.
PINNED_FIELDS = ("infiniter_id", "boss_fight_id")
