# The rooms of the chapter 1 to 3 fights: their settings, connections, monsters, chests, owners and finish conditions.
# The room script index adds rooms to ROOM_EVENTS, and the stage exit tables add finish conditions.

from typing import Optional
import os
import re

import gamedata
from features.story_data import chapter1 as story_ch1, chapter2 as story_ch2

_EVENTS_DIR = os.path.join(gamedata.DATA_DIR, "room_events")    # the room tables
_SCENES_DIR = os.path.join(_EVENTS_DIR, "raw")                   # each room's scene, as the game has it
_SCENE_FILE = re.compile(r"^[A-Za-z0-9]+\.(\d+)\.json$")          # a scene file, ending in its room id


# A data file, or None with a warning saying what stops working.
def _read(path: str, lost: str):
    try:
        return gamedata.read_json(path)
    except Exception as error:
        print(f"[fs] WARNING: could not load {path}: {error}; {lost}", flush=True)
        return None


# How many monsters each room has, from its scene.
# The game reports only that a wave died, not each monster, so a cleared room counts all of them for the kill tasks.
def _monster_totals() -> dict:
    totals = {}
    try:
        for name in os.listdir(_SCENES_DIR):
            found = _SCENE_FILE.match(name)
            if not found:
                continue
            count = (gamedata.read_json(os.path.join(_SCENES_DIR, name)).get("MonsterCountInfo") or {}).get("MonsterCount")
            if int(count or 0) > 0:
                totals[int(found.group(1))] = int(count)
    except Exception as error:
        print(f"[fs] WARNING: could not read room monster totals: {error}", flush=True)
    return totals


MONSTER_TOTALS = _monster_totals()    # room id -> its monsters
# Story documents given when a functional NPC is used: NPC -> item. These are the library's documents on floor 1012.
FIXED_DROP_NPCS = gamedata.table("functional_npc_fixed_drop_item_id")
# (floor, room number, NPC) -> the scene variable that must be set before using the NPC does anything.
# Until then the game puts the NPC back, so it must not count as used. Room 101107's NPC needs the Head Librarian's authority.
GATED_NPCS = {(1013, 9, 101107): "is_authorized"}


# What each chapter chest holds, empty chests left out. Without the file only the first chest is known.
def _chest_awards() -> dict:
    awards = _read(os.path.join(gamedata.DATA_DIR, "episode_box_awards.json"), "only the first chest has awards")
    if awards is None:
        return {10102: [{"id": 3, "count": 20}, {"id": 1007, "count": 3}, {"id": 1006, "count": 5},
                        {"id": 2, "count": 3000}]}
    return {int(chest): items for chest, items in awards.items() if items}


CHEST_AWARDS = _chest_awards()    # chest -> its items


# A floor's rooms from the connection tables: room number -> its room id, entry and exit sides and doors.
def _connections(rooms: dict) -> dict:
    return {int(number): {"logic_num": room["logic_num"], "start_dir": room.get("start_dir", 0),
                          "end_dir": room.get("end_dir", 0),
                          "connections": {int(side): door for side, door in room.get("connections", {}).items()}}
            for number, room in rooms.items()}


# Every floor's rooms: chapter 1's table, with the floors of chapters 2 and 3 added from their story files.
def _map_connect() -> dict:
    chapter_one = _read(os.path.join(_EVENTS_DIR, "chapter1_map_connect.json"), "doors will not lead anywhere") or {}
    return {int(floor): _connections(rooms) for floor, rooms in chapter_one.items() if floor != "_comment"}


MAP_CONNECT = _map_connect()    # floor (map number) -> its rooms


# A chapter 2 or 3 story file. Adds its floors to MAP_CONNECT, and gives its room scenes and stage floors.
# Returns (the file, room id -> scene, stage -> (floor number, floor, first room)); all empty if unreadable.
def _story_chapter(file_name: str, chapter: int) -> tuple:
    raw = _read(os.path.join(gamedata.DATA_DIR, file_name), f"chapter {chapter}'s doors and scenes are missing")
    if raw is None:
        return {}, {}, {}
    for floor, table in raw.get("map_connect", {}).items():
        MAP_CONNECT[int(floor)] = _connections(table.get("rooms", {}))
    scenes = {int(room): scene for room, scene in raw.get("room_scene", {}).items()}
    floor_maps = {int(number): int(floor) for number, floor in raw.get("floor_maps", {}).items()}
    stage_floors = {}
    for stage, node in raw.get("nodes", {}).items():
        number = node.get("floor_idx", 0)
        if number and number in floor_maps:
            stage_floors[int(stage)] = (number, floor_maps[number], node.get("first_room_id"))
    return raw, scenes, stage_floors


# Chapter 2: its file, room scenes and where its stages are played.
CHAPTER2_FILE, CHAPTER2_SCENES, CHAPTER2_STAGE_FLOORS = _story_chapter("chapter2_nodes.json", 2)
# Chapter 3's scenes and stage floors are never read (on the list of unused things).
CHAPTER3_FILE, CHAPTER3_SCENES, CHAPTER3_STAGE_FLOORS = _story_chapter("chapter3_nodes.json", 3)


# On a floor with several stages, the stage each room belongs to: (floor, room number) -> stage.
# A room in two stages' ranges goes to the later one. `floor_key` is the stage table's floor field.
# This differs from the stage a room's finish settles (see the stage exit tables).
def _room_owners(stages: dict, floor_key: str) -> dict:
    by_floor: dict = {}
    for stage, info in stages.items():
        floor = info.get(floor_key)
        if floor is not None:
            by_floor.setdefault(floor, []).append(stage)
    owners = {}
    for floor, on_floor in by_floor.items():
        if len(on_floor) < 2:
            continue
        for number, room in (MAP_CONNECT.get(floor, {}) or {}).items():
            room_id = (room or {}).get("logic_num")
            if room_id is None:
                continue
            owner = None
            for stage in sorted(on_floor):
                info = stages.get(stage) or {}
                first, last = info.get("first_room_id"), info.get("last_room_id")
                if first and last and min(first, last) <= room_id <= max(first, last):
                    owner = stage
            if owner is not None:
                owners[(floor, number)] = owner
    return owners


# Chapter 1's and 2's room owners; both empty if either cannot be worked out.
def _both_owners() -> tuple:
    try:
        return (_room_owners(story_ch1.NODE_TO_FLOOR, "floor_id"),
                _room_owners(story_ch2.STORY.node_floors, "scene_map"))
    except Exception as error:
        print(f"[fs] WARNING: could not work out the room owners: {error}", flush=True)
        return {}, {}


CH1_OWNERS, CH2_OWNERS = _both_owners()    # shared floors' rooms -> stage


# (floor, room number) of the last room of a chapter 2 stage, or None.
def ch2_last_room(stage: int) -> Optional[tuple]:
    info = story_ch2.STORY.node_floors.get(stage)
    if not info:
        return None
    floor, last_room = info.get("scene_map"), info.get("last_room_id")
    if floor is None or last_room is None:
        return None
    for number, room in (MAP_CONNECT.get(floor, {}) or {}).items():
        if (room or {}).get("logic_num") == last_room:
            return floor, number
    return None


# The game's room finish condition types. A room's fight ends when every condition it declares is met.
FINISH_GAIN_ITEM = 0    # an item is picked up
FINISH_KILL_ALL = 1     # every monster is dead
FINISH_TIME_OUT = 2     # a time limit passes
FINISH_USE_NPC = 3      # an NPC is used
FINISH_STORY_END = 4    # a story ends
FINISH_ENTER_ROOM = 5   # the room is entered
FINISH_TIMELINE_END = 6    # a timeline ends
FINISH_STORY_BEGIN = 7  # a story starts


# The room tables of chapters 1 to 3: room id -> settings, and room id -> its finish conditions.
# Chapters 2 and 3 are added to chapter 1's.
def _room_tables() -> tuple:
    events, conditions = {}, {}
    for chapter in (1, 2, 3):
        path = os.path.join(_EVENTS_DIR, f"chapter{chapter}_room_events.json")
        rows = _read(path, f"chapter {chapter}'s finish conditions and chests are missing") or {}
        for room, info in rows.items():
            events[int(room)] = info
            conditions[int(room)] = {int(kind): detail
                                     for kind, detail in (info.get("finish_condition_types") or {}).items()}
    return events, conditions


ROOM_EVENTS, FINISH_CONDITIONS = _room_tables()    # every chapter's rooms

# Room -> the story that plays when its tower room is entered (from the data file).
ROOM_STORIES = gamedata.table("tower_room_story_ids")
