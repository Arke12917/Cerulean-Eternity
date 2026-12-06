# What upgrades cost and how far they go.

import os

import gamedata

COSTS_PATH = os.path.join(gamedata.DATA_DIR, "buddy_equip_progression_costs.json")    # the upgrade costs
PRIVILEGES_PATH = os.path.join(gamedata.DATA_DIR, "guild_leader_privileges.json")    # Guild Leader perks


# A JSON table, or empty with a warning that says what stops working.
def _load(path: str, effect: str) -> dict:
    try:
        return gamedata.read_json(path)
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; {effect}")
        return {}


# Breakthrough, potential, talent, skill and weapon costs, as read from the game's tables.
COSTS = _load(COSTS_PATH, "upgrades will cost and unlock nothing")
# The Guild Leader privileges, among them reforging and salvaging with refunds.
PRIVILEGES = _load(PRIVILEGES_PATH, "Guild Leader Privileges will be inert")
print(f"[gate] STARTUP: loaded progression costs from {COSTS_PATH} ({'OK' if COSTS else 'MISSING'})", flush=True)

# The currency most upgrades also cost: Orelium.
COIN_ITEM = 2
# Experience each character book gives, by item id.
CHARACTER_BOOKS = {1000: 100, 1001: 100, 1002: 500, 1003: 2500, 1004: 12000}
# Experience each weapon book gives, by item id.
WEAPON_BOOKS = {1005: 50, 1006: 350, 1007: 1400, 1008: 5600, 1009: 4000}
# Experience needed for each level:
CHARACTER_LEVEL_EXP = gamedata.table("level_exp_cost")       # characters
WEAPON_LEVEL_EXP = gamedata.table("equip_level_exp_cost")    # weapons
# Coins each weapon level also costs, which salvage refunds.
WEAPON_LEVEL_COINS = gamedata.table("equip_level_coin_cost")
# The highest level at each breakthrough, for characters and weapons alike.
LEVEL_CAPS = {1: 20, 2: 40, 3: 60, 4: 70, 5: 80, 6: 90}
DEFAULT_LEVEL_CAP = 20    # for a breakthrough not listed
# A weapon's limits by its quality: 3 is blue, 4 purple, 5 gold.
WEAPON_MAX_BREAK = {3: 4, 4: 5, 5: 6}    # highest breakthrough
WEAPON_MAX_SYNC = {3: 3, 4: 5, 5: 5}     # highest synchronization
# For a weapon not in the catalog, and for a quality without limits above:
DEFAULT_QUALITY = 3      # treated as blue
DEFAULT_MAX_BREAK = 4    # highest breakthrough
DEFAULT_MAX_SYNC = 5     # highest synchronization
# Each character's potential item: 20001 for the first character, and so on for the first thirty.
POTENTIAL_ITEMS = {1001000 + number: 20000 + number for number in range(1, 31)}
# What each skill level costs and which breakthrough it needs, from the game's skill table (tools/gen_skill_levels.py).
_SKILL_TABLE = _load(os.path.join(gamedata.DATA_DIR, "skill_levels.json"), "skills cannot be raised")
# Skill id -> {level: [breakthrough needed to raise it, {item id: count}]}; the item 2 is Orelium.
SKILL_LEVELS = _SKILL_TABLE.get("skills", {})
# The highest level the upgrade screen trains (the game's SkillVirtualMaxLevel); potential adds the levels above it.
SKILL_MAX_TRAINED = _SKILL_TABLE.get("max_raw", 10)
# Percentages in the privilege table are in ten thousandths.
PERCENT_SCALE = 10000
