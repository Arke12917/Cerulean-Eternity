# What picking an earlier chapter 1 to 3 stage drops from a run's history. Only these chapters have backtracking.

from typing import NamedTuple, Optional

from features.story_run.tables import HistoryTables

# Chapter 1's maze rooms (floor, room number) belong to stage 5, the stage with the maze.
# Their events can name no stage and no room the stage tables know, so they are placed with that stage.
MAZE_ROOMS = {(1011, 1): 5, (1011, 9): 5}
MAZE_STAGE = 5    # the chapter 1 stage with the maze
# The floor-wide switches saying the maze was entered; replaying its stage or an earlier one must clear them.
MAZE_SWITCHES = ("is_enter_maze", "is_enter_maze2")


# What a backtrack drops.
class Trimmed(NamedTuple):
    kept: list        # the events that remain
    rooms: set        # (floor, room number) of the dropped events
    dropped: int      # how many events were dropped


# Where a stage comes in its chapter, or None if the chapter has no such stage.
def stage_order(tables: HistoryTables, scope: str, stage: Optional[int]) -> Optional[int]:
    if stage is None:
        return None
    if scope == "ch1":
        return tables.ch1_order.get(stage)
    chapter = tables.chapter(scope)
    return stage if chapter is not None and stage in chapter.nodes else None


# The stages whose rooms include a room id on a floor: (first room, last room, stage), lowest first.
def _spanning(tables: HistoryTables, scope: str, floor: int, room_id: int) -> list:
    chapter = tables.chapter(scope)
    spans = []
    for stage, row in chapter.nodes.items():
        first, last = row.get("first_room_id"), row.get("last_room_id")
        if row.get(chapter.floor_key) == floor and first is not None and last is not None and first <= room_id <= last:
            spans.append((first, last, stage))
    return sorted(spans)


# The chapter 1 stage a room belongs to, or None. Of the stages spanning it, the one starting latest.
# Between stages starting in the same room, the one ending latest.
def ch1_stage_of(tables: HistoryTables, floor: int, room_id: Optional[int]) -> Optional[int]:
    if room_id is None:
        return None
    spans = _spanning(tables, "ch1", floor, room_id)
    return spans[-1][2] if spans else None


# Where a room comes in its chapter, from the stage it belongs to. Shared rooms count for the latest stage.
def room_order(tables: HistoryTables, scope: str, floor, room) -> Optional[int]:
    chapter = tables.chapter(scope)
    if floor is None or room is None or chapter is None:
        return None
    room_id = chapter.room_id(floor, room)
    if room_id is None:
        return None
    if scope == "ch1":
        stage = ch1_stage_of(tables, floor, room_id)
        return tables.ch1_order.get(stage) if stage is not None else None
    spans = _spanning(tables, scope, floor, room_id)
    return max(stage for _first, _last, stage in spans) if spans else None


# The one chapter 2 stage a room belongs to, or None if several or none share it.
def _only_owner(tables: HistoryTables, floor, room: Optional[int]) -> Optional[int]:
    room_id = tables.ch2.room_id(floor, room)
    if room_id is None:
        return None
    spans = _spanning(tables, "ch2", floor, room_id)
    return spans[0][2] if len(spans) == 1 else None


# Where the latest finished stage ending in this room comes, or None. Only chapters 1 and 2 keep such rooms.
def finished_end_order(tables: HistoryTables, scope: str, floor: int, room: int, finished: list) -> Optional[int]:
    if floor is None or room is None or scope not in ("ch1", "ch2"):
        return None
    chapter = tables.chapter(scope)
    room_id = chapter.room_id(floor, room)
    if room_id is None:
        return None
    orders = [stage_order(tables, scope, stage) for stage, row in chapter.nodes.items()
              if row.get(chapter.floor_key) == floor and row.get("last_room_id") == room_id and stage in finished]
    return max((order for order in orders if order is not None), default=None)


# Where an event comes: by its stage, else by its room.
def _event_order(tables: HistoryTables, scope: str, event: dict) -> Optional[int]:
    stage = event.get("n")
    order = stage_order(tables, scope, stage) if stage is not None else None
    if order is not None:
        return order
    return room_order(tables, scope, event.get("f"), event.get("r"))


# Where an event comes for a backtrack to `cutoff`. A chapter 1 maze room event that cannot be placed goes with the maze stage.
# A later chapter 2 event in a room only an earlier stage owns goes with that stage.
def _backtrack_order(tables: HistoryTables, scope: str, event: dict, cutoff: int) -> Optional[int]:
    order = _event_order(tables, scope, event)
    if order is None and scope == "ch1":
        owner = MAZE_ROOMS.get((event.get("f"), event.get("r")))
        if owner is not None:
            order = stage_order(tables, scope, owner)
    if scope == "ch2" and order is not None and order >= cutoff:
        owner = _only_owner(tables, event.get("f"), event.get("r"))
        owner_order = stage_order(tables, "ch2", owner) if owner is not None else None
        if owner_order is not None and owner_order < order:
            order = owner_order
    return order


# The room of an event as (floor, room number), or None.
def _room_of(event: dict) -> Optional[tuple]:
    floor, room = event.get("f"), event.get("r")
    return (floor, room) if floor is not None and room is not None else None


# Rooms a backtrack must not undo: the last room of a finished stage before `cutoff`.
# Their events are kept up to the second time the room was entered (all of them if it was only entered once).
# Room -> that event number.
def _protected(tables: HistoryTables, scope: str, events: list, cutoff: int, finished: list) -> dict:
    entries: dict = {}
    for number, event in enumerate(events):
        if event.get("k") == "enter_room" and _room_of(event):
            entries.setdefault(_room_of(event), []).append(number)
    protected = {}
    for room, numbers in entries.items():
        order = finished_end_order(tables, scope, room[0], room[1], finished)
        if order is not None and order < cutoff:    # only a finished stage before the one picked protects it
            protected[room] = numbers[1] if len(numbers) > 1 else len(events)
    return protected


# Whether a chapter 2 switch belongs to an opened treasure chest: its switch is named by the chest's number.
def _chest_switch(event: dict, opened_chests: set) -> bool:
    if event.get("k") != "scene_var":
        return False
    name = (event.get("p") or {}).get("name")
    return name is not None and str(name).isdigit() and int(name) in opened_chests


# What picking the stage at `cutoff` drops: every event from that stage on. Protected rooms and opened chests' switches stay.
# The maze switches are dropped when the maze stage or an earlier one is picked.
def trim(tables: HistoryTables, scope: str, events: list, cutoff: int, finished: list,
         opened_chests: set) -> Trimmed:
    covers_maze = reaches_maze(tables, scope, cutoff)
    protected = _protected(tables, scope, events, cutoff, finished)
    kept, rooms, dropped = [], set(), 0
    for number, event in enumerate(events):
        room = _room_of(event)
        if room is not None and number < protected.get(room, -1):
            kept.append(event)
        elif scope == "ch2" and _chest_switch(event, opened_chests):
            kept.append(event)
        elif covers_maze and event.get("k") == "scene_var" and (event.get("p") or {}).get("name") in MAZE_SWITCHES:
            dropped += 1
        else:
            order = _backtrack_order(tables, scope, event, cutoff)
            if order is None or order < cutoff:
                kept.append(event)
                continue
            dropped += 1
            if room is not None:
                rooms.add(room)
    return Trimmed(kept, rooms, dropped)


# Whether picking the stage at `cutoff` replays chapter 1's maze.
def reaches_maze(tables: HistoryTables, scope: str, cutoff: int) -> bool:
    maze = stage_order(tables, scope, MAZE_STAGE) if scope == "ch1" else None
    return maze is not None and cutoff <= maze
