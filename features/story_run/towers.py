# The tower layout the game receives when a stage is entered: its floors, rooms, doors and where the player stands.

from typing import Callable, Optional

from features.story_run import layouts
from features.story_run.tables import Chapter, HistoryTables

PASSED = 1      # a room's status once cleared, in the game's room states
LOCKED = 2      # a door's state when locked, in the game's lock states
UNLOCKED = 3    # a door's state when open


# Where doors lead, as the game receives it, from (door left by, door arrived at, room reached) entries.
def _doors(entries: list) -> list:
    return [{"src_dir": source, "target_dir": target, "target_room_num": room} for source, target, room in entries]


# One door of a room, to the room `target`. The game's name for its state is spelled "locak_state".
def door(target: int, locked: bool) -> dict:
    return {"target_room_num": target, "locak_state": LOCKED if locked else UNLOCKED}


# One room. `maze` holds a maze room's doors, `random` its random doors.
def room(number: int, room_id: int, passed: bool, doors: list, maze: Optional[list] = None,
         random: tuple = ()) -> dict:
    return {"room_num": number, "room_id": room_id, "status": PASSED if passed else 0, "pack_custom_info": "",
            "pack_special_status": "", "random_room": False, "random_room_connect": _doors(random),
            "lock_list": doors, "maze_room": maze is not None, "maze_room_connect": _doors(maze or []),
            "maze_room_status": 0, "maze_room_group_id": 0, "room_tp_open": passed}


# One floor, numbered from 1.
def floor(map_id: int, rooms: list, number: int) -> dict:
    return {"map_id": map_id, "room_tbl": rooms, "status": 0, "floor_idx": number, "preview_status": False}


# A whole tower. The game is told uuid 1 before anyone is logged in.
def tower(tower_id: int, floors: list, position: tuple, uuid: int, stage: int = 0, door_entered: int = 0) -> dict:
    floor_number, room_number = position
    return {"tower_id": tower_id, "floor_list": floors, "start_floor_idx": 1, "cur_floor_idx": floor_number,
            "cur_room_num": room_number, "cur_tp_dir": door_entered, "tower_uuid": uuid or 1, "node_id": stage}


# The tower of a stage that is a single room. `route` is the stage's row naming its floor, room and entrance.
def single_room(tower_id: int, route: dict, uuid: int) -> dict:
    only = room(route["room_num"], route["room_id"], False, [])
    del only["maze_room_status"], only["maze_room_group_id"]    # not sent for these stages
    return tower(tower_id, [floor(route["floor_id"], [only], 1)], (1, route["room_num"]), uuid,
                 door_entered=route.get("cur_tp_dir", 0))


# The connections of a room, as the story tables list them.
def connections(chapter: Chapter, map_id: int, number: int) -> list:
    return list(chapter.rooms.get(map_id, {}).get(number, {}).get("connections", {}).values())


# The number of the room with a room id on a floor, or None.
def room_number(chapter: Chapter, map_id: int, room_id: int) -> Optional[int]:
    return next((number for number, row in chapter.rooms.get(map_id, {}).items()
                 if row["logic_num"] == room_id), None)


# Chapter 1

# Whether a chapter 1 stage has the doors with an unlock condition open.
def has_unlock(tables: HistoryTables, stage: int, routes: dict) -> bool:
    place = tables.ch1_order.get(stage, -1)
    unlock_place = tables.ch1_order.get(layouts.CH1_UNLOCK_STAGE, 1 << 30)    # never reached if it has no place
    return place >= unlock_place and (routes.get(layouts.CH1_UNLOCK_DOOR) is True or place > unlock_place)


# Whether a chapter 1 door is locked.
# A saved door change decides first; then the locks of the stage's entrance, the table's own locks, and unlock conditions.
def ch1_door_locked(map_id: int, number: int, connection: dict, entrance_locks: set, routes: dict,
                    unlocked: bool) -> bool:
    target = connection["target_room_num"]
    saved = "%s:%d-%d" % (map_id, min(number, target), max(number, target))
    if saved in routes:
        return not routes[saved]
    if (map_id, number, target) in entrance_locks or connection.get("locked"):
        return True
    return bool(connection.get("unlock_condition")) and not unlocked


# The rooms reachable from `start` without using the (from, to) doors in `closed`.
def _reachable(rooms: dict, start: int, closed: set) -> set:
    found, waiting = {start}, [start]
    while waiting:
        current = waiting.pop()
        for connection in rooms.get(current, {}).get("connections", {}).values():
            target = connection["target_room_num"]
            if (current, target) not in closed and target not in found:
                found.add(target)
                waiting.append(target)
    return found


# The doors between a chapter 1 stage's first room and other stages' first rooms, which are locked both ways.
# Returns (locks as (floor, from, to), rooms they would cut off). If any room would be cut off, nothing is locked.
def ch1_entrance_locks(chapter: Chapter, stage: int) -> tuple[set, set]:
    row = chapter.nodes[stage]
    map_id = row["floor_id"]
    rooms = chapter.rooms.get(map_id, {})
    start = room_number(chapter, map_id, row["first_room_id"])
    if start is None:
        return set(), set()
    first_rooms = {other["first_room_id"]: number for number, other in chapter.nodes.items()}
    closed = set()
    for connection in rooms[start].get("connections", {}).values():
        target = connection["target_room_num"]
        owner = first_rooms.get(rooms.get(target, {}).get("logic_num"))
        if owner not in (None, stage):
            closed.update({(start, target), (target, start)})
    if not closed:
        return set(), set()
    cut_off = _reachable(rooms, start, set()) - _reachable(rooms, start, closed)
    if cut_off:
        return set(), cut_off
    return {(map_id, source, target) for source, target in closed}, set()


# Chapter 1's floors, with the cleared rooms, locked doors and maze rooms.
def ch1_floors(chapter: Chapter, cleared: set, locked: Callable) -> list:
    floors = []
    for number, map_id in enumerate(chapter.floors, 1):
        rooms = [room(room_num, row["logic_num"], (map_id, room_num) in cleared,
                      [door(c["target_room_num"], locked(map_id, room_num, c))
                       for c in connections(chapter, map_id, room_num)],
                      layouts.CH1_MAZE_DOORS.get((map_id, room_num)),
                      layouts.CH1_RANDOM_DOORS.get((map_id, room_num), ()))
                 for room_num, row in sorted(chapter.rooms.get(map_id, {}).items())]
        floors.append(floor(map_id, rooms, number))
    return floors


# Chapters 2 and 3

# Whether a chapter 2 door has closed behind the player by `stage`.
def closed_behind(stage: Optional[int], map_id: int, number: int, target: int) -> bool:
    entry = layouts.CH2_CLOSING_DOORS.get((map_id, number), {})
    return stage is not None and target in entry and stage >= entry[target]


# The maze rooms of chapter 2's maze floor that are not on its floor map.
def _ch2_extra_rooms(cleared: set) -> list:
    return [room(number, room_id, (layouts.CH2_MAZE_FLOOR, number) in cleared, [], layouts.CH2_MAZE_DOORS[number])
            for number, room_id in layouts.CH2_MAZE_ROOMS.items()]


# Chapter 2's floors. `stage` is the stage being played, or None, which decides the doors closed behind.
def ch2_floors(chapter: Chapter, cleared: set, stage: Optional[int]) -> list:
    floors = []
    for number, map_id in enumerate(chapter.floors, 1):
        rooms = []
        for room_num, row in sorted(chapter.rooms.get(map_id, {}).items()):
            doors = [door(c["target_room_num"],
                          bool(c.get("locked")) or closed_behind(stage, map_id, room_num, c["target_room_num"]))
                     for c in connections(chapter, map_id, room_num)]
            hub = map_id == layouts.CH2_MAZE_FLOOR and room_num == layouts.CH2_MAZE_HUB
            rooms.append(room(room_num, row["logic_num"], (map_id, room_num) in cleared, doors,
                              layouts.CH2_MAZE_DOORS[layouts.CH2_MAZE_HUB] if hub else None))
        if map_id == layouts.CH2_MAZE_FLOOR:
            rooms.extend(_ch2_extra_rooms(cleared))
        floors.append(floor(map_id, rooms, number))
    return floors


# Chapter 3's floors, with every door open.
def ch3_floors(chapter: Chapter, cleared: set) -> list:
    return [floor(map_id, [room(room_num, row["logic_num"], (map_id, room_num) in cleared,
                                [door(c["target_room_num"], False) for c in connections(chapter, map_id, room_num)])
                           for room_num, row in sorted(chapter.rooms.get(map_id, {}).items())], number)
            for number, map_id in enumerate(chapter.floors, 1)]


# Positions

# Where a chapter 2 resume position is shown: anywhere in the maze is its first room, and a few are moved.
def ch2_shown_position(stage: Optional[int], map_id: int, number: int) -> int:
    maze = (layouts.CH2_MAZE_HUB, *layouts.CH2_MAZE_ROOMS)
    if map_id == layouts.CH2_MAZE_FLOOR and number in maze:
        number = layouts.CH2_MAZE_HUB
    return layouts.CH2_SHOWN_AS.get((stage, map_id, number), number)


# Where the player stands, as (floor number, room number).
# The resume position (floor, room number) is used when it is on the stage's floor or a later one; otherwise `start`.
def resumed_position(floors: list, start: tuple, resume: Optional[tuple]) -> tuple:
    if resume is None or resume[0] not in floors:
        return start
    position = (floors.index(resume[0]) + 1, resume[1])
    return position if position[0] >= start[0] else start
