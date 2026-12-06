# Revive prices: which price list each stage uses.

import os

import gamedata

PRICES_PATH = os.path.join(gamedata.DATA_DIR, "point_reborn.json")    # each stage's price list and the lists


# Two tables: stage -> its price list's number, and number -> the list, giving the item and cost of each revive.
# Without the file no stage allows reviving.
def load_prices() -> tuple[dict, dict]:
    try:
        table = gamedata.read_json(PRICES_PATH)
        return ({int(stage): int(number) for stage, number in table.get("points", {}).items()},
                {int(number): prices for number, prices in table.get("reborn", {}).items()})
    except Exception as error:
        print(f"[gate] WARNING: could not load {PRICES_PATH}: {error}; in-fight revive will be refused")
        return {}, {}


# STAGE_PRICES: stage -> price list number. PRICES: number -> {"cost_id": items, "cost_num": amounts}, per revive.
STAGE_PRICES, PRICES = load_prices()
