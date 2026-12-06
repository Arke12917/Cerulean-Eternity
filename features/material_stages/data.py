# The material stage tables, and how each stage's one-room fight is set up.

import os

import gamedata

CATALOG_PATH = os.path.join(os.path.dirname(gamedata.DATA_DIR), "material_epi_data.json")    # the stage list


# The stage list: each entry's number, stage and material kind. Empty, with a warning, if unreadable.
def _load_catalog() -> list:
    try:
        return gamedata.read_json(CATALOG_PATH).get("episodes", [])
    except Exception as error:
        print(f"[gate] WARNING: could not load {CATALOG_PATH}: {error}; no material epi catalog available")
        return []


CATALOG = _load_catalog()    # every stage in screen order
# Stage -> its entry number in the list, which star records are saved under.
ID_BY_STAGE = {entry["episode_id"]: entry["id"] for entry in CATALOG if "episode_id" in entry and "id" in entry}

# Stage list number -> {"open_episode": the stage that must have stars first (0 for none), "open_star": how many, "sweep_stars":
# the stars this stage needs before it can be swept}, from the game's own tables (tools/gen_material_unlock.py).
UNLOCK = {int(entry): row for entry, row in (gamedata.read_data_or_warn(
    "material_unlock.json", "every resource stage will be open and sweepable") or {}).get("stages", {}).items()}
DEFAULT_SWEEP_STARS = 3    # the stars every sweep condition in the game asks for, used for a stage the table does not list
DROP_GROUPS = gamedata.table("material_award_groups")    # drop group -> the items and their count ranges
STAGE_DROP_GROUP = gamedata.table("material_perrun_group")    # stage -> the group it drops from by default
# The three star goals every stage shares: pass it, and two harder ones.
STAR_CONDITIONS = gamedata.table("material_star_conditions")
FIRST_CLEAR_REWARDS = [{"id": 3, "count": 10}]    # 10 Rune Shards for a stage's first clear
_SINGLE_ROOMS = gamedata.table("material_single_room_stages")    # (stage, room) of every stage's one fight
_FIGHT_OVERRIDES = gamedata.table("material_stage_fight_override")    # stages whose fight has another number
FIGHT_DIRECTION = 1    # the entrance direction the single room is entered from


# A fight's room number: the fight number with a 0 after its first three digits.
def _room_of_fight(fight: int) -> int:
    digits = str(fight)
    return int(digits[:3] + "0" + digits[3:]) if len(digits) >= 4 else fight


# Stage -> the one-room fight it opens, with its star goals and first-clear reward if it has a drop group.
def _stages() -> dict:
    stages = {}
    for stage, room in _SINGLE_ROOMS:
        fight = _FIGHT_OVERRIDES.get(stage)
        tower, room = (fight, _room_of_fight(fight)) if fight is not None else (stage, room)
        extras = ({"star_conditions": STAR_CONDITIONS, "first_clear_rewards": FIRST_CLEAR_REWARDS}
                  if stage in STAGE_DROP_GROUP else {})
        stages[stage] = dict(tower_id=tower, floor_id=tower, room_num=1, room_id=room, cur_tp_dir=FIGHT_DIRECTION,
                             **extras)
    return stages


STAGES = _stages()    # every material stage's fight, by stage
