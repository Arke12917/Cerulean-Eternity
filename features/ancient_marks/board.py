# Ancient Mark tables and board rules: where pieces fit, upgrading and splitting them. Both servers use this.

import os
import random
from typing import Optional

import gamedata

_GRID = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "puzzle_grid.json"))    # shapes and boards
_CONFIG = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "puzzle_cfg.json"))    # marks and their attributes

# Shape id -> rotation -> the cells it covers, relative to its position. A board is a shape with rotation 0.
SHAPES = {int(shape): {int(turn): [tuple(cell) for cell in cells] for turn, cells in turns.items()}
          for shape, turns in _GRID["graphs"].items()}
MARKS = {int(mark): row for mark, row in _CONFIG["marks"].items()}    # mark item id -> its table row
ATTRIBUTES = {int(key): row for key, row in _CONFIG["attrs"].items()}    # attribute id -> its group and weight
# Character -> its board's shape and unlock condition.
_BOARDS = {int(character): row for character, row in _GRID["area_open"].items()}
_CONDITIONS = {int(key): row for key, row in _GRID["unlock_conditions"].items()}    # condition -> levels needed
# Quality -> shape -> (currency, amount) it costs to raise a mark of that quality.
_UPGRADE_COSTS = {int(quality): {int(shape): tuple(cost) for shape, cost in costs.items()}
                  for quality, costs in _CONFIG["up_quality"].items()}
_BREAKDOWN = {int(key): tuple(award) for key, award in _CONFIG["decompose"].items()}    # award id -> what it gives

# The answers to the game's requests. Only 0 is in the game's error table, so the game shows no message.
OK, FAILED = 0, 1
LOWEST_QUALITY, HIGHEST_QUALITY = 3, 5    # a new mark has the lowest; each upgrade raises it by one
REFINABLE = 1    # a mark's "CanRefine" when its attributes can be changed


# The shape of a character's board, or 0 if it has none.
def board_id(character: int) -> int:
    board = _BOARDS.get(int(character))
    return board["graph"] if board and board["condition"] in _CONDITIONS else 0


# Whether a character's breakthrough and level have opened its board.
def board_unlocked(character: int, break_lv: int, lv: int) -> bool:
    board = _BOARDS.get(int(character))
    needed = _CONDITIONS.get(board["condition"]) if board else None
    return bool(needed) and break_lv >= needed["break_lv"] and lv >= needed["lv"]


# The board cells a mark covers at a rotation and position, or None if it cannot be placed there.
def piece_cells(item_id: int, rotation: int, position: list) -> Optional[list]:
    mark = MARKS.get(int(item_id))
    shape = SHAPES.get(mark["GraphID"]) if mark else None
    if not shape or len(position or []) < 2:
        return None
    cells = shape.get(int(rotation))
    if cells is None:
        return None
    return [(position[0] + dx, position[1] + dy) for dx, dy in cells]


# Whether every placement, as (mark, rotation, position), fits on the character's board without overlapping.
def validate_layout(character: int, placements: list) -> bool:
    board = SHAPES.get(board_id(character))
    if not board:
        return False
    free = set(board[0])
    for item_id, rotation, position in placements:
        cells = piece_cells(item_id, rotation, position)
        if not cells or len(set(cells)) != len(cells):
            return False
        for cell in cells:
            if cell not in free:
                return False
            free.discard(cell)
    return True


# A character's board and the pieces on it, as the game and the fight receive them.
def build_graph(character: int, pieces: dict) -> dict:
    placed = [{"id": piece["id"], "quality": piece["quality"], "rotate_count": piece["rotate_count"],
               "position": list(piece["position"]), "attr_list": list(piece["attr_list"]), "uuid": piece["uuid"]}
              for piece in sorted(pieces.values(), key=lambda piece: piece["uuid"])
              if piece.get("buddy_id") == character and piece.get("position")]
    return {"id": board_id(character), "puzzle_place_infos": placed}


# A new mark's attributes: as many different ones from its attribute group as it has, each drawn by weight.
def roll_attributes(mark: dict) -> list:
    pool = [(attribute, row["Weight"]) for attribute, row in ATTRIBUTES.items()
            if row["GroupId"] == mark["AttrGroupId"]]
    drawn = []
    for _draw in range(min(mark["AttrCount"] or 0, len(pool))):
        remaining = random.uniform(0, sum(weight for _attribute, weight in pool))
        for index, (attribute, weight) in enumerate(pool):
            remaining -= weight
            if remaining <= 0 or index == len(pool) - 1:    # the last one if rounding leaves none
                drawn.append(attribute)
                pool.pop(index)
                break
    return drawn


# (item, count) for breaking down a lowest quality mark, or None.
def decompose_award(item_id: int, quality: int) -> Optional[tuple]:
    mark = MARKS.get(int(item_id))
    if not mark or quality != LOWEST_QUALITY:
        return None
    return _BREAKDOWN.get(mark["DecomposeAwardId"])


# (currency, amount) it costs to raise a mark of this quality, or None.
def up_quality_cost(item_id: int, quality: int) -> Optional[tuple]:
    mark = MARKS.get(int(item_id))
    return _UPGRADE_COSTS.get(quality, {}).get(mark["GraphID"]) if mark else None


# The kinds of attribute in a list, as the table's attribute type ids.
def _attribute_kinds(attributes: list) -> set:
    return {ATTRIBUTES[attribute]["AttrId"] for attribute in attributes if attribute in ATTRIBUTES}


# Whether `spare` can raise `piece`: another lowest quality copy of the same mark with different attribute kinds.
def can_upgrade_with(piece: dict, spare: dict) -> bool:
    return (piece["uuid"] != spare["uuid"] and piece["quality"] < HIGHEST_QUALITY and spare["id"] == piece["id"]
            and spare["quality"] == LOWEST_QUALITY
            and not _attribute_kinds(piece["attr_list"]) & _attribute_kinds(spare["attr_list"]))


# (item, count) for changing `changes` attributes of a mark, or None if it cannot be refined.
def refine_cost(item_id: int, changes: int) -> Optional[tuple]:
    mark = MARKS.get(int(item_id))
    if not mark or mark.get("CanRefine") != REFINABLE:
        return None
    return mark["RefineItemId"], mark["RefineItemCount"] * changes


# Whether each (attribute, new attribute) change swaps one the mark has for one of its group it does not have.
def validate_refine(piece: dict, changes: list) -> bool:
    mark = MARKS.get(piece["id"])
    if not mark or not changes:
        return False
    group = {attribute for attribute, row in ATTRIBUTES.items() if row["GroupId"] == mark["AttrGroupId"]}
    held, taken = set(piece["attr_list"]), set()
    for current, wanted in changes:
        if current not in piece["attr_list"] or wanted not in group or wanted in held or wanted in taken:
            return False
        taken.add(wanted)
    return True


# The attribute lists of the lowest quality marks an upgraded mark splits back into, or None.
def disassemble(piece: dict) -> Optional[list]:
    mark = MARKS.get(piece["id"])
    if not mark or piece["quality"] <= LOWEST_QUALITY or not mark["AttrCount"]:
        return None
    size, attributes = mark["AttrCount"], piece["attr_list"]
    return [attributes[start:start + size] for start in range(0, len(attributes) - size + 1, size)] or None
