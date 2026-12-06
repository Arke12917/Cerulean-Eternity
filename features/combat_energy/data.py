# The ultimate and combo energy of a fight.
# The fight server adds them up from the game's magic reports, so a saved run can restore them.

import os

import gamedata


# The game's magics that change ultimate or combo energy: magic id -> how, from the game's magic table.
def _magics() -> dict:
    path = os.path.join(gamedata.DATA_DIR, "energy_magics.json")
    try:
        return {int(key): row for key, row in gamedata.read_json(path)["magics"].items()}
    except Exception as error:
        print(f"[fs] WARNING: could not load {path}: {error}; ultimate and combo energy are not tracked", flush=True)
        return {}


MAGICS = _magics()    # the energy magics
# The game's attribute numbers for energy.
ULT = 108                      # a hero's ultimate energy
ULT_MAX = 109                  # and its most
COMBO = 159                    # the team's combo meter
COMBO_MAX = 160                # and its most
DEFAULT_COMBO_MAX = 1000.0     # the combo meter's size until the game reports one
# A restored ultimate this close to full is treated as full.
FULL_ULT_SHARE = 0.98
GOD_UUID = 9999                # the unit number of the invisible "God" unit that owns the combo meter
REMOVE_ACTION = 15             # the game's magic report type for a magic being removed (16 is a close)
BURST_MAGIC = 1999254          # the combo burst's camera effect: cast when a burst starts, aborted when it ends
# A magic with no effect of its own. While the God unit carries it, the patched game keeps the link at stage two.
LINK_HOLD_MAGIC = 1999086
# The shares of a full meter where the game changes the link's stage.
LINK_LOW_SHARE = 0.38        # above this the meter is partly filled
LINK_FULL_SHARE = 0.99999    # above this it counts as full
# The game's combo link states: a stage and, within it, a child state.
STAGE_ONE = 1
STAGE_TWO = 2    # the second link stage
CHARGING = 1     # the stage's combo move is not ready yet
FULL = 2       # the stage's combo move can be used
BURST = 3      # a burst is running
