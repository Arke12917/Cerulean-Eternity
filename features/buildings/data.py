# The building tables from the game's data, and the building numbers that are not in them.
# A table that cannot be read is left empty, with a warning, so that the rest of the server still runs.

import os

import gamedata

# Building types, in the game's BUILDING_TYPE numbers. 1 is the tower the others require and 5 the workshop.
TOWER = 1
FIELD_STATION = 2     # sends characters on commissions
TRADE_STATION = 3     # produces materials over time
CLARITY_BUILDING = 4  # its level sets how much Clarity can be stored


# One data file's contents.
def _read(name: str) -> dict:
    return gamedata.read_json(os.path.join(gamedata.DATA_DIR, name))


# Warns that a table could not be read.
def _warn(name: str, error: Exception, effect: str) -> None:
    print(f"[gate] WARNING: could not load {os.path.join(gamedata.DATA_DIR, name)}: {error}; {effect}")


try:
    _levels = _read("building_levels.json")
    # Building type -> level -> its upgrade requirements and cost.
    LEVELS = {int(kind): {int(level): row for level, row in table["levels"].items()}
              for kind, table in _levels.items() if kind != "_conditions"}
    # Condition id -> what it requires.
    CONDITIONS = {int(condition): row for condition, row in _levels.get("_conditions", {}).items()}
except Exception as error:
    LEVELS, CONDITIONS = {}, {}
    _warn("building_levels.json", error, "building level-up data will be empty")

try:
    _factory = _read("building_factory.json")
    FACTORY_SLOTS = {int(slot["id"]): slot for slot in _factory["slots"]}    # the Trade Station's production slots
    # Material id -> the Trade Station level, speed and capacity for producing it.
    FACTORY_MATERIALS = {int(material): row for material, row in _factory["materials"].items()}
except Exception as error:
    FACTORY_SLOTS, FACTORY_MATERIALS = {}, {}
    _warn("building_factory.json", error, "Factory (Trade Station) data will be empty")

try:
    _commissions = _read("building_adventure.json")
    COMMISSION_TYPES = {row["type"]: row for row in _commissions["types"]}    # type -> its levels and task counts
    COMMISSIONS = {row["id"]: row for row in _commissions["tasks"]}          # commission id -> quality and rewards
    COMMISSIONS_BY_QUALITY: dict = {}                                              # quality -> commission ids, in file order
    for _row in _commissions["tasks"]:
        COMMISSIONS_BY_QUALITY.setdefault(_row["quality"], []).append(_row["id"])
    QUALITIES = {row["quality"]: row for row in _commissions["quality_tiers"]}    # quality -> duration and clue odds
    CLUES = {int(clue): row for clue, row in _commissions["clues"].items()}      # clue id -> reward and drop rules
    # Team limit id -> which characters a commission needs.
    TEAM_LIMITS = {int(limit): row for limit, row in _commissions["buddy_limits"].items()}
except Exception as error:
    COMMISSION_TYPES, COMMISSIONS, COMMISSIONS_BY_QUALITY, QUALITIES, CLUES, TEAM_LIMITS = {}, {}, {}, {}, {}, {}
    _warn("building_adventure.json", error, "Adventure (Field Station) data will be empty")

try:
    # Chapter chest id -> the items in it. Chest commissions open the player's next unopened chapter chest.
    CHEST_AWARDS = {int(chest): [(item["id"], item["count"]) for item in items]
                    for chest, items in _read("episode_box_awards.json").items()}
except Exception as error:
    CHEST_AWARDS = {}
    _warn("episode_box_awards.json", error, "real chapter treasure-chest awards will be empty")

try:
    # Chest id -> chest group.
    CHEST_GROUPS = {int(chest): int(group) for chest, group in _read("episode_box_groups.json").items()
                    if chest != "_comment"}
    # Story stage -> the chest group found in it.
    STAGE_CHEST_GROUPS = {int(stage): int(group) for stage, group in _read("episode_box_node_groups.json")["nodes"].items()}
except Exception as error:
    CHEST_GROUPS, STAGE_CHEST_GROUPS = {}, {}
    print(f"[gate] WARNING: could not load episode box group data: {error}; "
          f"BOX-dispatch real-chest pull will have nothing eligible")

try:
    _tasks = _read("building_tasks.json")
    TASK_GROUP_ID = _tasks["group_id"]    # the building task list's group. Nothing reads it (on the list of unused things)
    TASKS = {int(task["id"]): task for task in _tasks["tasks"]}    # building task id -> its goal and rewards
except Exception as error:
    TASK_GROUP_ID, TASKS = 30200, {}
    _warn("building_tasks.json", error, "Babel Tower task list will be empty")

# Currencies, in the game's item ids:
TOWER_SAND = 31       # the building currency: upgrades, rerolls and speed-ups
CLARITY = 34          # recovers over time up to the Clarity building's capacity
# Clarity building level -> the most Clarity that recovers.
CLARITY_CAPACITY = {1: 100, 2: 200, 3: 300, 4: 400, 5: 500}
CLARITY_SECONDS = 1080    # one Clarity recovers every 18 minutes

# The Trade Station speed-up: what one use costs, as the game's building settings give it (SpeedUpItemId and SpeedUpItemCount).
SPEEDUP_ITEM_ID = 31    # the item paid, which is Tower Sand
SPEEDUP_COST = 200    # of that item per use
# Commission rerolls:
FREE_REROLLS = 1    # free per commission
REROLL_COST = 50    # Tower Sand for each one after
# A commission number nothing reads (on the list of unused things).
FIXED_BRANCH_TASK_ID = 33
