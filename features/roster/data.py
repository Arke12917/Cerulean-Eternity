# The character and weapon tables.

import os

import gamedata
from features.roster import skill_levels

CHARACTERS_PATH = os.path.join(gamedata.DATA_DIR, os.pardir, "buddy_data.json")    # every character
WEAPONS_PATH = os.path.join(gamedata.DATA_DIR, os.pardir, "weapon_data.json")      # every weapon
STORIES_PATH = os.path.join(gamedata.DATA_DIR, "buddy_archives.json")              # their Profile Story entries

# Characters taken from the Chinese version. They are marked hidden in the table but offered anyway.
BACKPORTED = {1001025, 1001030, 1001029}
WEAPON_NUMBER_BASE = 1000    # a character's starter weapon is numbered this far above the character's own number
STARTER_WEAPON_QUALITY = 3   # the blue quality, whose weapon a character is unlocked with
# Whether an upgrade sends only the changed card. Setting BEACON_SINGLE_PUSH=0 sends whole lists again.
SINGLE_PUSH = os.environ.get("BEACON_SINGLE_PUSH", "1") != "0"
SKILL_MAX_LEVELS = skill_levels.load_max_levels()    # skill -> the highest level it can reach


# The playable characters in table order, numbered from 1. Ones without skills or hidden are left out.
def load_characters() -> list:
    try:
        table = gamedata.read_json(CHARACTERS_PATH)
    except Exception as error:
        print(f"[gate] WARNING: could not load {CHARACTERS_PATH}: {error}; no characters will be sent")
        return []
    characters: list = []
    for record in table.get("buddies", []):
        if not record.get("skills"):
            continue
        if not record.get("visible", True) and record.get("id") not in BACKPORTED:
            continue
        number = len(characters) + 1
        characters.append({
            "id": record["id"],
            "weapon_id": record["weapon_id"],
            "fashion_id": record["fashion_id"],
            "skills": record["skills"],
            "all_fashions": record.get("all_fashions") or [record["fashion_id"]],
            "buddy_uuid": number,
            "weapon_uuid": WEAPON_NUMBER_BASE + number,
        })
    return characters


# Every weapon: weapon item -> its row, including whose weapon it is.
def load_weapons() -> dict:
    try:
        table = gamedata.read_json(WEAPONS_PATH)
    except Exception as error:
        print(f"[gate] WARNING: could not load {WEAPONS_PATH}: {error}; no weapon catalog available")
        return {}
    return {int(weapon): row for weapon, row in table.get("weapons", {}).items()}


# Each character's Profile Story entries. Without the table every character has none.
def load_stories() -> dict:
    try:
        return {int(character): entries
                for character, entries in gamedata.read_json(STORIES_PATH)["by_buddy"].items()}
    except Exception as error:
        print(f"[gate] WARNING: could not load {STORIES_PATH}: {error}; "
              "Profile Story entries will be empty for every buddy")
        return {}


CHARACTERS = load_characters()                               # the playable characters, in order
CATALOG = {row["id"]: row for row in CHARACTERS}             # character -> its row
WEAPONS = load_weapons()                                     # weapon item -> its row
# Character -> the blue weapon they are unlocked with.
STARTER_WEAPONS = {row["buddy_id"]: weapon for weapon, row in WEAPONS.items()
                   if row["quality"] == STARTER_WEAPON_QUALITY}
STORIES = load_stories()                                     # character -> Profile Story entries
