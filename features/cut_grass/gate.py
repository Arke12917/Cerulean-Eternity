# The Cut Grass stage list on the game server.

import gamedata
from core.connection import Connection

# Each stage: its mode number, stage id, floor, name, difficulty, stars needed and the stage before it.
STAGES = gamedata.table("cut_grass_stages")
# Stars needed -> the star chest's reward id. Nothing records stars or claimed chests (on the list of bugs to fix).
STAR_BOXES = {3: 450100, 6: 450101, 9: 450102}


# Sends every stage as open, with no stars, floors or claimed chests. An error is only logged.
def push_stages(player: Connection) -> None:
    try:
        claimed: list = []    # claimed star chests, never recorded
        stages = [{"cut_grass_id": stage[0], "is_lock": False, "condition_list": [], "history_max_floor": 0}
                  for stage in STAGES]
        boxes = sorted(box for box in STAR_BOXES if box in claimed)
        player.push("gs2c_cut_grass_epi_list", {"cut_grass_list": stages, "star_num": 0, "star_box_list": boxes})
        player.log(f"[gate] pushed gs2c_cut_grass_epi_list ({len(stages)} stages, all unlocked, 0 stars, "
                   f"boxes {boxes})")
    except Exception as error:
        player.log(f"[gate] push cut_grass_epi_list failed: {error}")
