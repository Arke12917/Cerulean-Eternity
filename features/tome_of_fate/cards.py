# Which fight room a Tome of Fate card leads to. Both servers must pick the same one.

import zlib

from features.tome_of_fate import run_data as data


# The (room, weight) choices of a card: those of the room group named by its first argument.
def _rooms(card: dict) -> list:
    arguments = card.get("arg") or []
    if not arguments:
        return []
    return [(room, weight) for room, weight in data.CARD_ROOM_GROUPS.get(str(arguments[0]), []) if weight > 0]


# Whether a card leads to a fight room.
def has_fight_room(card: dict) -> bool:
    return bool(_rooms(card))


# The card's room, drawn by weight from a number made from the stage, floor and card, so it is always the same.
# A card with no rooms uses the floor's own room.
def room_id(stage: int, floor: int, card: dict, floor_room: int) -> int:
    rooms = _rooms(card)
    if not rooms:
        return floor_room
    draw = zlib.crc32(f"{stage}:{floor}:{card['id']}".encode()) % sum(weight for _room, weight in rooms)
    for room, weight in rooms:
        if draw < weight:
            return room
        draw -= weight
    return floor_room
