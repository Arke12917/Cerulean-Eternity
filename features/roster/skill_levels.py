# A character's skill levels, shared by menus and combat.

import os

import state_store
import gamedata

# The file with the highest level of each skill, which the game keeps in its skill level config.
SKILL_MAX_LEVELS_PATH = os.path.join(os.path.dirname(gamedata.DATA_DIR), "skill_max_levels.json")
# The skill levels that each potential step adds, from the game's advance table (UpSkillLv).
# Only the fifth entry is not 0: the advance that is potential 4 adds 2 levels.
UPSKILL_CURVE = [0, 0, 0, 0, 2, 0, 0]


# The highest level of each skill as a table from skill id to level, empty when the file cannot be read.
# The warning goes to `log` when there is one, and then no skill gets a bonus or a limit.
def load_max_levels(path: str = SKILL_MAX_LEVELS_PATH, log=None) -> dict:
    try:
        data = gamedata.read_json(path)
    except Exception as e:
        if log:
            log(f"[gate] WARNING: could not load {path}: {e}; skill level bonus/cap disabled")
        return {}
    return {int(sid): lv for sid, lv in data.get("skill_max_levels", {}).items()}


# Skill id -> its highest level, read once at start.
MAX_LEVELS = load_max_levels()


# The level a skill has through the character's `advance` alone: 1 plus what each step up to it adds.
def virtual_level_for_advance(advance: int) -> int:
    return 1 + sum(UPSKILL_CURVE[:min(int(advance), len(UPSKILL_CURVE))])


# The level of the skill `skill_id` of the character `buddy_id` as the menus show it and the fight uses it.
# It is the level the player upgraded to plus the bonus of `advance`, at most the skill's highest level.
# `advance` is the one in effect, so a potential switched off gives no bonus.
def level(account_id: str, buddy_id: int, skill_id: int, advance: int) -> int:
    raw = state_store.get_skill_progress(account_id, buddy_id, skill_id)["lv"]
    return min(raw + virtual_level_for_advance(advance) - 1, MAX_LEVELS.get(int(skill_id), raw))
