# Tome of Fate's Chests of Fate: which drop table a ring's chests use, rolling them and sorting what they give.

import random
from typing import Optional

import state_store
from core import item_ids
from features.tome_of_fate import data


# The drop layer a ring's chests roll. For a ring that lets the player choose, the chosen one, or None if nothing is chosen.
# Returns (layer or None, the choice made or None).
def layer_for(account_id: str, ring: dict) -> tuple[Optional[int], Optional[int]]:
    if ring["drop_type"] != data.CHOOSABLE_DROP:
        return ring["drop"], None
    chosen = state_store.get_curse_drop_selection(account_id).get(ring["drop"])
    option = ((data.DESTINY.get("select") or {}).get(str(ring["drop"])) or {}).get(str(chosen))
    return (option["drop"] if option else None), chosen


# One roll of a drop layer as {item: count}. A layer is [kind, cells]; each cell is (cell, chance, times).
# The random numbers are drawn in the cells' order.
def roll_layer(layer_id: int) -> dict:
    layer = (data.DESTINY.get("layers") or {}).get(str(layer_id))
    if not layer:
        return {}
    cells = data.DESTINY.get("cells") or {}
    if layer[0] == data.WEIGHTED_LAYER:    # one cell, picked by weight; the last one if rounding leaves none
        remaining = random.uniform(0, sum(cell[1] for cell in layer[1]))
        picked = []
        for cell in layer[1]:
            remaining -= cell[1]
            if remaining <= 0:
                picked = [cell]
                break
        picked = picked or [layer[1][-1]]
    else:    # every cell has its own chance out of 10,000
        picked = [cell for cell in layer[1] if random.randint(1, 10000) <= cell[1]]
    dropped: dict = {}
    for cell_id, _chance, times in picked:
        item, least, most = cells[str(cell_id)]
        dropped[item] = dropped.get(item, 0) + random.randint(least, most) * times
    return dropped


# Several rolls of a drop layer added together.
def roll(layer_id: int, times: int) -> dict:
    total: dict = {}
    for _roll in range(times):
        for item, count in roll_layer(layer_id).items():
            total[item] = total.get(item, 0) + count
    return total


# The Ancient Marks in a haul, one entry per mark.
def marks_in(haul: dict) -> list:
    return [item for item, count in haul.items() if item in item_ids.PUZZLE_IDS for _copy in range(count)]


# The other items in a haul, as (item, count), leaving out empty ones.
def plain_items(haul: dict) -> list:
    return [(item, count) for item, count in haul.items() if item not in item_ids.PUZZLE_IDS and count > 0]


# Drops marks this version of the game does not have, then marks beyond what the mark bag can hold, from `haul`.
# Returns (unknown marks removed, marks that did not fit).
def fit_marks(account_id: str, haul: dict, known_marks) -> tuple[list, int]:
    unknown = [item for item in haul if item in item_ids.PUZZLE_IDS and item not in known_marks]
    for item in unknown:
        haul.pop(item)
    marks = marks_in(haul)
    room = max(0, data.MARK_BAG_LIMIT - len(state_store.get_puzzles(account_id)))
    if len(marks) <= room:
        return unknown, 0
    for item in set(marks):
        haul[item] = marks[:room].count(item)
    return unknown, len(marks) - room
