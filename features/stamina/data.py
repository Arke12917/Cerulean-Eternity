# What entering each stage costs in stamina.

import os

import gamedata

COSTS_PATH = os.path.join(gamedata.DATA_DIR, "point_fight_cost.json")    # each stage's [first, repeat] costs
# Version episode stages (type 21 in the table) always spend their first clear cost; other stages their repeat cost.
VERSION_EPISODE = 21
SPENT_COUNTER = "spent_4"    # the achievement counter of stamina (item 4) spent
SPENT_ACHIEVEMENTS = {1027}    # the achievement condition counting spent stamina


# Each stage with a cost: stage -> {"type", "cost": [first clear, repeat]}. Without the table nothing is counted.
def load_costs() -> dict:
    try:
        return {int(stage): row for stage, row in gamedata.read_json(COSTS_PATH).get("points", {}).items()}
    except Exception as error:
        print(f"[gate] WARNING: could not load {COSTS_PATH}: {error}; stamina tasks will not count")
        return {}


COSTS = load_costs()    # each stage's cost
