# Reads the story file of chapter 2 or 3, which share one layout.

import os
from typing import NamedTuple

import gamedata


# One chapter's story tables.
class ChapterStory(NamedTuple):
    nodes: dict          # stage -> its tag, floor and first and last rooms, as in the file
    next_main: dict      # stage -> the next stage on the main line
    gap_after: dict      # stage -> the story-only stages passed before the next main stage
    fight_id: int        # the chapter's tower
    point_id: int        # the chapter's story episode
    floor_order: list    # the floors (map numbers) in the order the tower's floor numbers count them
    map_connect: dict    # floor -> room number -> the room's id, entry and exit sides and doors
    floors: dict         # floor -> room number -> room id
    room_numbers: dict   # floor -> room id -> room number
    node_floors: dict    # stage -> where it is played: floor, rooms and entry side
    room_scene: dict     # room id -> its scene's name and details


# The rooms of every floor in the file.
def _rooms(raw: dict) -> dict:
    return {
        int(floor): {
            int(number): {"logic_num": room["logic_num"], "start_dir": room.get("start_dir", 0),
                          "end_dir": room.get("end_dir", 0),
                          "connections": {int(side): door for side, door in room.get("connections", {}).items()}}
            for number, room in table.get("rooms", {}).items()}
        for floor, table in raw.get("map_connect", {}).items()}


# Where each stage with a floor is played, entering by its first room.
def _node_floors(nodes: dict, floor_order: list, map_connect: dict, room_numbers: dict) -> dict:
    places = {}
    for stage, node in nodes.items():
        floor_number = node.get("floor_idx", 0)    # counted from 1; 0 for a stage with no floor
        if not floor_number or not 1 <= floor_number <= len(floor_order):
            continue
        floor = floor_order[floor_number - 1]
        first_room = node.get("first_room_id")
        first_number = room_numbers.get(floor, {}).get(first_room)
        side = 0    # the side the room is entered from; 0 when the room is not on the floor
        if first_number is not None:
            side = map_connect.get(floor, {}).get(first_number, {}).get("start_dir", 0)
        places[stage] = {"tag": node.get("tag"), "floor_idx": floor_number, "scene_map": floor,
                         "first_room_id": first_room, "last_room_id": node.get("last_room_id"),
                         "first_room_num": first_number, "start_dir": side, "is_story": False}
    return places


# The chapter in the file at `path`. Raises when the file is missing or wrong.
def _read(path: str, default_fight_id: int) -> ChapterStory:
    raw = gamedata.read_json(path)
    nodes = {int(key): value for key, value in raw.get("nodes", {}).items()}
    next_main = {int(key): int(value) for key, value in raw.get("next_main_node_id", {}).items()}
    gap_after = {int(key): [int(stage) for stage in value]
                 for key, value in raw.get("story_gap_nodes_after", {}).items()}
    floor_order = [int(raw["floor_maps"][str(number)]) for number in range(1, raw.get("floor_max", 4) + 1)]
    map_connect = _rooms(raw)
    floors = {floor: {number: room["logic_num"] for number, room in rooms.items()}
              for floor, rooms in map_connect.items()}
    room_numbers = {floor: {room["logic_num"]: number for number, room in rooms.items()}
                    for floor, rooms in map_connect.items()}
    return ChapterStory(nodes, next_main, gap_after, int(raw.get("fight_id", default_fight_id)), raw.get("point_id", 0),
                   floor_order, map_connect, floors, room_numbers,
                   _node_floors(nodes, floor_order, map_connect, room_numbers),
                   {int(key): value for key, value in raw.get("room_scene", {}).items()})


# The chapter in data/<file_name>; every table is empty, with a warning, if the file cannot be read.
# `default_fight_id` is the chapter's tower when the file does not name it.
def load(file_name: str, default_fight_id: int) -> ChapterStory:
    path = os.path.join(gamedata.DATA_DIR, file_name)
    try:
        return _read(path, default_fight_id)
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; this chapter will not be sent", flush=True)
        return ChapterStory({}, {}, {}, default_fight_id, 0, [], {}, {}, {}, {}, {})
