# The Stellar Resonance stage and task tables, and the fixed rows the server keeps open.

import os

import gamedata

STAGES_PATH = os.path.join(gamedata.DATA_DIR, "version_episode_stages.json")    # the three stages' table
TASKS_PATH = os.path.join(gamedata.DATA_DIR, "version_episode_tasks.json")      # the event tasks' table

try:
    _stages = gamedata.read_json(STAGES_PATH)["stages"]
except Exception as error:
    _stages = []
    print(f"[gate] WARNING: could not load {STAGES_PATH}: {error}; Stellar Resonance will have no stages")

# Stage id -> the fight it opens, its single room, its listed details, entry cost and coin reward.
STAGES = {stage["point_id"]: dict(
    tower_id=stage["fight_id"], floor_id=stage["map_id"], room_num=1, room_id=stage["room_id"], cur_tp_dir=0,
    name=stage["name"], difficulty=stage["difficulty"], recom_fight_val=stage["recom_fight_val"],
    fight_cost=stage["fight_cost"], award_group=stage["award_group"], reward=stage["reward"]) for stage in _stages}

try:
    # Task id -> its goal (clear one stage, or earn a total of coins) and its reward.
    TASKS = {int(task["id"]): task for task in gamedata.read_json(TASKS_PATH)["tasks"]}
except Exception as error:
    TASKS = {}
    print(f"[gate] WARNING: could not load {TASKS_PATH}: {error}; Stellar Resonance tasks will be empty")

CLEAR_STAGE_GOAL = "clear_point"    # the goal kind for clearing one stage; the other kind counts coins

SLOTS = (600001, 600006, 600011)    # the stage in each of the three slots, easiest first
# Stage id -> its "entry" row: the first of the rows the Chinese game rotated daily, which stays open here.
ENTRY_ROWS = {600001: 1001, 600006: 1011, 600011: 1021}
DEFAULT_ENTRY_ROW = 1001    # the row for a stage without one, which no listed stage is
ACTIVITY_ID = 1             # the event's number in its messages
COIN_ITEM = 42              # the event's coin, which every stage rewards (item 42 in the game's item table)
ACTIVITY_OPEN = 1           # the event status the screen treats as open
