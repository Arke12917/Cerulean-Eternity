# The new player task tables, and the game's numbers the server uses with them.

import os

import gamedata


# One table's `key`, or an empty value with a warning, so a missing table only empties its part of the screen.
def _load(name: str, key: str, empty, effect: str):
    path = os.path.join(gamedata.DATA_DIR, name)
    try:
        return gamedata.read_json(path)[key]
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; {effect}")
        return empty


# Every task: its id, phase, goal type, target value and the goal's settings.
TASKS = _load("newbie_task_conditions.json", "tasks", [], "Wall Shadow's Sightings task list will be empty")
# Phase id -> its reward.
PHASE_REWARDS = _load("newbie_task_group_awards.json", "groups", {}, "Wall Shadow's Sightings phase rewards will be empty")
# Task id (as text) -> its reward.
TASK_REWARDS = _load("newbie_task_awards.json", "tasks", {}, "Wall Shadow's Sightings per-task rewards will be empty")

PHASES = (201, 202, 203, 204, 205, 206, 207)    # the seven phases' ids, in the order they unlock
PHASE_OPEN = 0       # the phase state the game shows for the phase being worked on
PHASE_CLAIMED = 4    # the state of a phase whose reward was claimed

# The goal types, named as in the game's condition table.
STAGE_PASSED = 1024          # cond_episode_had_pass: pass a stage of any kind
CHARACTERS_AT_LEVEL = 1046   # cond_buddy_synthesize_grade: characters at a level
WEAPONS_AT_LEVEL = 1049      # cond_buddy_weapon_synthesize_grade: weapons at a level
SKILL_UPGRADES = 1037        # cond_appoint_num_buddy_skillup_cnt: how many characters had their skills upgraded this often; setting: [upgrades each]
STORY_STAGE_CLEARED = 1083   # cond_chapter_node_finish: clear a story stage
PERIPHERAL_STARS = 1086      # cond_week_acty_perpare_epi_star: stars on a Peripheral Area stage; settings: [stage, stars]
ITEM_SPENT = 1120            # cond_cost_item_hisotry: how much of an item was spent; its setting is the item
ENDLESS_SCORE = 1102         # cond_infinite_episode_score: a Brute Force score
BUILDING_LEVEL = 1132        # cond_building_level: a building at a level; its setting is the building type
STAGE_STARS = 1128           # cond_episode_history_star: stars on a stage
MARK_UPGRADES = 1134         # cond_puzzle_up_level: Ancient Mark upgrades
DRAWS = 1140                 # cond_draw_count_history: banner draws
AFFECTION_LEVEL = 1145       # the highest affection level of any character
BOSS_PASSED = 1153           # cond_pass_boss_fight: beat an Echoes boss

TUTORIAL_STAGE = 10030001    # the "General" character tutorial, passed when all its floors are
