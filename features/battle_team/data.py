# The tables a fight squad is built from. A file that cannot be read empties its table.

import os

import gamedata
from features.roster import data as roster_data

_SERVER_DIR = os.path.dirname(gamedata.DATA_DIR)    # the game server's folder, which holds two of the skill lists

STARTER_CHARACTER = 1001001    # the single hero sent when a fight has no squad: the first starting character
STARTER_OUTFIT = 3001001       # and the outfit it wears, also used for any character without one of its own
# The game's hero type in a fight: 0 is a hero of the player's own.
OWN_HERO = 0
# The game's squad member types and the fight hero type each becomes.
# 1 is the player's own, 2 a preset trial hero (type 1) and 3 a friend's support character.
HERO_TYPES = {1: 0, 2: 1, 3: 0}
TRIAL_MEMBER = 2      # a preset trial hero, sent with only its character and place
SUPPORT_MEMBER = 3    # a friend's support character
SUPPORT_HERO_UUID_BASE = 2000    # heroes outside the main place are numbered from here plus their place

OUTFITS = {row["id"]: row["fashion_id"] for row in roster_data.CHARACTERS}    # character -> default outfit
CHARACTERS = {row["id"]: row for row in roster_data.CHARACTERS}                # character -> its row


# A character -> ids table from the data file at `path`, passed through `ids` for each character.
# Empty with a warning, saying what stops working, if it cannot be read.
def _by_character(path: str, ids, lost: str) -> dict:
    try:
        return {int(key): ids(value) for key, value in gamedata.read_json(path).items()}
    except Exception as error:
        print(f"[fs] WARNING: could not load {path}: {error}; {lost}", flush=True)
        return {}


# The skills on a character's six fight buttons; the game only shows buttons whose skill it is sent.
# The game lists a skill once per button, so repeats are dropped.
BUTTON_SKILLS = _by_character(os.path.join(_SERVER_DIR, "default_skill_list.json"),
                              lambda skills: sorted(set(skills)), "only the attack and ultimate buttons will show")
# The skill ids for the battle skill message. They come from a different table from BUTTON_SKILLS.
# Sending that table's ids here crashes the game's fight screen.
BATTLE_SKILLS = _by_character(os.path.join(_SERVER_DIR, "battle_skill_list.json"),
                              lambda skills: sorted(set(skills)), "battle skills will not be sent")
# Each character's skill effects, whose levels set how strong the skills are in a fight and the levels shown.
SKILL_EFFECTS = _by_character(os.path.join(gamedata.DATA_DIR, "buddy_skill.json"),
                              lambda row: list(row.get("Skill", [])), "trial heroes' skill levels will stay at 1")


# The preset squads of fixed-squad stages and the preset heroes they use.
def _presets() -> tuple:
    try:
        return (gamedata.read_json(os.path.join(gamedata.DATA_DIR, "chapter_team.json")),
                gamedata.read_json(os.path.join(gamedata.DATA_DIR, "fixed_buddy.json")))
    except Exception as error:
        print(f"[fs] WARNING: could not load the trial hero tables: {error}; "
              f"trial heroes will fight with the player's own levels", flush=True)
        return {}, {}


# Stage id (as text) -> its floors' presets, and preset hero id (as text) -> the hero.
# A floor preset's "BuddyRobot" gives each trial character's preset hero.
CHAPTER_TEAMS, PRESET_HEROES = _presets()
