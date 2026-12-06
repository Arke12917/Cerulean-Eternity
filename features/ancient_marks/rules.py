# What each Ancient Mark request changes. Nothing is saved here: each plan lists the changes, or is None if refused.

from typing import NamedTuple, Optional

import state_store
from features.ancient_marks import board

# The saved fields of a mark that is not on any board.
OFF_BOARD = {"buddy_id": 0, "position": [], "rotate_count": 0}


# New saved fields per mark, and the characters whose boards change.
class Changes(NamedTuple):
    fields: dict       # mark uuid -> the saved fields to replace
    characters: set    # characters to send again


# The saved fields of a mark taken off its board, as a new record.
def _taken_off() -> dict:
    return {**OFF_BOARD, "position": []}


# New marks for these item ids as (item, quality, attributes), skipping items not in the mark table.
# Returns (pieces, items skipped).
def new_pieces(item_ids: list) -> tuple[list, list]:
    pieces, skipped = [], []
    for item_id in item_ids:
        mark = board.MARKS.get(item_id)
        if mark:
            pieces.append((item_id, mark["Quality"], board.roll_attributes(mark)))
        else:
            skipped.append(item_id)
    return pieces, skipped


# Takes the listed marks off their boards.
def peel_off(bag: dict, uuids: list) -> Changes:
    changes = Changes({}, set())
    for uuid in uuids:
        piece = bag.get(str(uuid))
        if piece:
            if piece.get("buddy_id"):
                changes.characters.add(piece["buddy_id"])
            changes.fields[uuid] = _taken_off()
    return changes


# Whether a character can take these placements on its open board, along with the marks staying there.
def _fits(account_id: str, bag: dict, changes: Changes, character: int, placements: list) -> bool:
    progress = state_store.get_buddy_progress(account_id, character)
    if not progress or not board.board_unlocked(character, progress["break_lv"], progress["lv"]):
        return False
    moving = {placement["uuid"] for placement in placements}
    layout = [(piece["id"], piece["rotate_count"], piece["position"]) for piece in bag.values()
              if piece.get("buddy_id") == character and piece["uuid"] not in moving and piece["uuid"] not in changes.fields]
    for placement in placements:
        piece = bag[str(placement["uuid"])]
        owner = piece.get("buddy_id")
        if owner and owner != character and changes.fields.get(piece["uuid"], {}).get("buddy_id") != 0:
            return False    # still on another character's board
        layout.append((piece["id"], placement.get("rotate_count") or 0, placement.get("position") or []))
    return board.validate_layout(character, layout)


# Puts marks on boards, after first clearing the board of `uninstall` if given. All placements must fit.
def place(account_id: str, bag: dict, placements: list, uninstall: int) -> Optional[Changes]:
    changes = Changes({}, set())
    if uninstall:
        changes.characters.add(uninstall)
        for piece in bag.values():
            if piece.get("buddy_id") == uninstall:
                changes.fields[piece["uuid"]] = _taken_off()
    by_character: dict = {}
    for placement in placements:
        character = placement.get("buddy_id") or 0
        if not bag.get(str(placement.get("uuid"))) or not character:
            return None
        by_character.setdefault(character, []).append(placement)
    for character, wanted in by_character.items():
        if not _fits(account_id, bag, changes, character, wanted):
            return None
        for placement in wanted:
            changes.fields[placement["uuid"]] = {"buddy_id": character,
                                                 "position": list(placement.get("position") or []),
                                                 "rotate_count": placement.get("rotate_count") or 0}
            changes.characters.add(character)
    return changes


# What breaking down marks gives.
class Breakdown(NamedTuple):
    uuids: list        # the marks to delete
    awards: dict       # item -> count given for lowest quality marks
    splits: list       # new lowest quality marks as (item, quality, attributes) from upgraded ones
    characters: set    # characters whose boards lose a mark


# Breaks down marks: lowest quality ones give items, upgraded ones split back into lowest quality marks.
def decompose(bag: dict, uuids: list) -> Optional[Breakdown]:
    pieces = [bag.get(str(uuid)) for uuid in uuids]
    if not pieces or any(piece is None for piece in pieces):
        return None
    result = Breakdown([piece["uuid"] for piece in pieces], {}, [], set())
    for piece in pieces:
        if piece["quality"] == board.LOWEST_QUALITY:
            award = board.decompose_award(piece["id"], piece["quality"])
            if not award:
                return None
            result.awards[award[0]] = result.awards.get(award[0], 0) + award[1]
        else:
            parts = board.disassemble(piece)
            if not parts:
                return None
            result.splits.extend((piece["id"], board.LOWEST_QUALITY, attributes) for attributes in parts)
        if piece.get("buddy_id"):
            result.characters.add(piece["buddy_id"])
    return result


# A change that costs currency or items: what to pay, the mark used up (or None) and the changes after.
class PaidChange(NamedTuple):
    cost: Optional[tuple]    # (currency, amount), or None if free
    used_up: Optional[int]    # the uuid of a mark consumed
    changes: Changes          # the changed mark and the characters to send again


# Whether the account holds the cost.
def _affordable(account_id: str, cost: tuple) -> bool:
    return state_store.get_res_amounts(account_id).get(cost[0], 0) >= cost[1]


# Raises a mark's quality with one spare copy, whose attributes it gains.
def upgrade(account_id: str, bag: dict, uuid, spare_uuids: list) -> Optional[PaidChange]:
    piece = bag.get(str(uuid))
    spares = [bag.get(str(spare)) for spare in spare_uuids]
    if not piece or len(spares) != 1 or spares[0] is None or not board.can_upgrade_with(piece, spares[0]):
        return None
    spare = spares[0]
    cost = board.up_quality_cost(piece["id"], piece["quality"])
    if cost and not _affordable(account_id, cost):
        return None
    fields = {piece["uuid"]: {"quality": piece["quality"] + 1,
                              "attr_list": list(piece["attr_list"]) + list(spare["attr_list"])}}
    characters = {owner.get("buddy_id") for owner in (piece, spare) if owner.get("buddy_id")}
    return PaidChange(cost, spare["uuid"], Changes(fields, characters))


# Swaps some of a mark's attributes for others of its group.
def refine(account_id: str, bag: dict, uuid, wanted: list) -> Optional[PaidChange]:
    piece = bag.get(str(uuid))
    swaps = [(change.get("attr_id"), change.get("target_attr_id")) for change in wanted]
    if not piece or not board.validate_refine(piece, swaps):
        return None
    cost = board.refine_cost(piece["id"], len(swaps))
    if not cost or not _affordable(account_id, cost):
        return None
    new = dict(swaps)
    fields = {piece["uuid"]: {"attr_list": [new.get(attribute, attribute) for attribute in piece["attr_list"]]}}
    characters = {piece["buddy_id"]} if piece.get("buddy_id") else set()
    return PaidChange(cost, None, Changes(fields, characters))
