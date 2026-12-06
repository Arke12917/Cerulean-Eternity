# Which room a stage starts in, and the pass the game shows the fight server to enter it.

import base64
import hashlib
import json
from typing import NamedTuple, Optional

from features.story_run import towers
from features.story_run.tables import Chapter

SEED_MASK = 0x7FFFFFFF    # the random seed is a positive 32-bit number


# Where a stage starts, with the floor numbers of stages that keep their own floor.
class StartRoom(NamedTuple):
    map_id: Optional[int]                  # the floor's map
    room_num: Optional[int]                # the room number on it
    endless_floor: Optional[int] = None    # the endless run's floor, from 1
    endless_time: int = 0                  # the endless run's seconds so far
    tutorial_floor: Optional[int] = None   # the character tutorial's floor, from 1
    tome_floor: Optional[int] = None       # the Tome of Fate run's floor, from 1


# The start of a stage whose row names its one room.
def single(row: dict) -> StartRoom:
    return StartRoom(row["floor_id"], row["room_num"])


# For a stage with a list of floor maps, the floor number kept within it and that floor's map.
def floor_of(row: dict, number: int) -> tuple[int, int]:
    floors = row["floors"]
    current = max(1, min(int(number or 1), len(floors)))
    return current, floors[current - 1]


# Chapter 2: the game's room if it is on the stage's floor; else the resume position there, else the first room.
# `retry_room` (a retry's special room) wins over all. `resume()` is only asked when needed.
def chapter2(chapter: Chapter, stage: int, room_num: int, retry_room: Optional[int], resume) -> StartRoom:
    row = chapter.nodes.get(stage, {})
    map_id = row.get("scene_map")
    if retry_room is not None:
        return StartRoom(map_id, retry_room)
    if isinstance(room_num, int) and room_num in chapter.rooms.get(map_id, {}):
        return StartRoom(map_id, room_num)
    position = resume()
    if position is not None and position[0] == map_id:
        return StartRoom(map_id, position[1])
    return StartRoom(map_id, row.get("first_room_num") or 0)


# Chapter 3: the game's room if it is on the stage's floor, else the first room.
def chapter3(chapter: Chapter, stage: int, room_num) -> StartRoom:
    row = chapter.nodes.get(stage, {})
    map_id = row.get("scene_map")
    if isinstance(room_num, int) and room_num in chapter.rooms.get(map_id, {}):
        return StartRoom(map_id, room_num)
    return StartRoom(map_id, row.get("first_room_num") or 0)


# Chapter 1: the room the game names on the floor it names. If either is missing, the stage's first room.
def chapter1(chapter: Chapter, stage_row: dict, floor_number: Optional[int], room_num: Optional[int]) -> StartRoom:
    map_id = None
    if isinstance(floor_number, int) and 1 <= floor_number <= len(chapter.floors):
        map_id = chapter.floors[floor_number - 1]
    if map_id is not None and room_num is not None:
        return StartRoom(map_id, room_num)
    map_id = stage_row["floor_id"]
    return StartRoom(map_id, towers.room_number(chapter, map_id, stage_row["first_room_id"]) or 0)


# The random seed of a room, the same each time the player enters that room number.
def random_seed(account_id: str, room_num: Optional[int]) -> int:
    return int(hashlib.md5(f"{account_id}:{room_num}".encode()).hexdigest()[:8], 16) & SEED_MASK


# Text as the pass holds it.
def encoded(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode()


# The pass: "hero:account:squad:state:check", each part but the hero and check encoded.
# The fight server reads the state's fields in this order. The check part changes every second.
def token(hero: int, account_id: str, squad_text: str, state: dict, now: float) -> str:
    check = hashlib.md5(f"{account_id}:{now}".encode()).hexdigest()
    return f"{hero}:{encoded(account_id)}:{squad_text}:{encoded(json.dumps(state))}:{check}"
