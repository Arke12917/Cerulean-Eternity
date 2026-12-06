# Which lines of a chapter's saved history count for the run being played. A history is a list of events.
# Each has a kind "k", and may have a story stage "n", floor "f", room number "r" and details "p".
# A "node" event with the detail "enter" marks where the player last picked a stage from the map.

from typing import Optional

from features.story_run.tables import HistoryTables


# Where the latest stage pick is, and the stage picked; (-1, None) without one.
def run_start(events: list) -> tuple[int, Optional[int]]:
    position, stage = -1, None
    for number, event in enumerate(events):
        if event.get("k") == "node" and (event.get("p") or {}).get("event") == "enter":
            position, stage = number, event.get("n")
    return position, stage


# The events after the latest stage pick, or all of them without one.
def current_run(events: list) -> list:
    position, _stage = run_start(events)
    return events[position + 1:] if position >= 0 else events


# Where a stage comes in the chapter: chapter 1 by its main line, later chapters by their number.
def _place(tables: HistoryTables, scope: str, stage: Optional[int]) -> Optional[int]:
    if stage is None:
        return None
    return tables.ch1_order.get(stage) if scope == "ch1" else stage


# The run's start as (position, stage's place), or None if the history names no stage at all.
def _bounds(tables: HistoryTables, scope: str, events: list) -> Optional[tuple[int, Optional[int]]]:
    position, stage = run_start(events)
    if position < 0 and not any(event.get("k") != "node" and event.get("n") is not None for event in events):
        return None
    return position, _place(tables, scope, stage)


# Whether event number `number` still counts. Events of the current run do.
# Earlier ones count if their stage comes before the one the run started at, or cannot be placed.
def _counts(number: int, start: tuple, place: Optional[int]) -> bool:
    position, start_place = start
    return number > position or start_place is None or place is None or place < start_place


# The stage the player has reached: from the latest stage change or room entry of the current run.
def reached_stage(events: list) -> Optional[int]:
    position, stage = run_start(events)
    for event in reversed(events[position + 1:]):
        if event.get("k") == "node":
            return (event.get("p") or {}).get("node_id") or event.get("n")
        if event.get("k") == "enter_room" and event.get("n") is not None:
            return event.get("n")
    return stage


# Whether an event of kind "node_finished" was saved for a room.
def room_finished_in(events: list, floor: int, room: int) -> bool:
    return any(event.get("f") == floor and event.get("r") == room and event.get("k") == "node_finished"
               for event in events)


# Whether a chapter 2 room cleared early must not count, because its stage never finished there.
def _early_finish(tables: HistoryTables, scope: str, events: list, floor: int, room: int) -> bool:
    if scope != "ch2" or tables.ch2.room_id(floor, room) not in tables.early_finish_rooms:
        return False
    return not room_finished_in(events, floor, room)


# The shared chapter 3 floor the run is on, or None. On it, rooms count by which stage they belong to.
def _shared_floor(tables: HistoryTables, scope: str, stage: Optional[int]) -> Optional[int]:
    floor = (tables.ch3.nodes.get(stage) or {}).get("scene_map")
    return floor if scope == "ch3" and floor in tables.shared_floors else None


# The rooms that count as cleared for the run, as (floor, room number), or None if the history names no stage.
# `ch3_stage` is the stage of a chapter 3 run being played, as (True, stage); otherwise (False, None).
# On a shared chapter 3 floor, a room counts if it belongs to an earlier stage and was cleared by that stage.
def cleared_rooms(tables: HistoryTables, scope: str, events: list, ch3_stage: tuple) -> Optional[set]:
    start = _bounds(tables, scope, events)
    if start is None:
        return None
    playing, stage = ch3_stage
    entry = stage if playing else reached_stage(events)
    shared = _shared_floor(tables, scope, entry)
    cleared = set()
    for number, event in enumerate(events):
        floor, room = event.get("f"), event.get("r")
        if event.get("k") != "room_cleared" or floor is None or room is None:
            continue
        if _early_finish(tables, scope, events, floor, room):
            continue
        if shared is not None and floor == shared:
            owner = tables.room_owner(floor, room)
            if owner is not None and owner < entry and event.get("n") == owner:
                cleared.add((floor, room))
        elif _counts(number, start, _place(tables, scope, event.get("n"))):
            cleared.add((floor, room))
    return cleared


# Which doors between rooms are open for the run: "floor:lower room-higher room" -> open or not.
# None if the history names no stage.
def route_status(tables: HistoryTables, scope: str, events: list) -> Optional[dict]:
    start = _bounds(tables, scope, events)
    if start is None:
        return None
    routes = {}
    for number, event in enumerate(events):
        if event.get("k") != "route_status":
            continue
        detail = event.get("p") or {}
        first, second, is_open = detail.get("a"), detail.get("b"), detail.get("open")
        floor = event.get("f")
        if first is None or second is None or is_open is None or floor is None:
            continue
        if _counts(number, start, _place(tables, scope, event.get("n"))):
            routes["%s:%d-%d" % (floor, min(first, second), max(first, second))] = is_open
    return routes
