# Which story stage a saved chapter 1 to 3 run resumes at.
# It is the stage saved with the run, or a later one that its history shows was reached.

from typing import Callable, Optional

from features.story_run import backtrack
from features.story_run.tables import Chapter, HistoryTables


# The latest stage a cleared room shows was reached: one whose rooms include it, past their first room.
def _furthest_cleared(chapter: Chapter, events: list) -> Optional[int]:
    furthest = None
    for event in events:
        if event.get("k") != "room_cleared":
            continue
        floor, room_id = event.get("f"), chapter.room_id(event.get("f"), event.get("r"))
        if room_id is None:
            continue
        for stage, row in chapter.nodes.items():
            first, last = row.get("first_room_id") or 0, row.get("last_room_id") or 0
            if row.get(chapter.floor_key) == floor and first < room_id <= last \
                    and (furthest is None or stage > furthest):
                furthest = stage
    return furthest


# The later of the saved stage and what the history shows. A stage the history names wins over cleared rooms.
def _later(saved: Optional[int], named: Optional[int], from_rooms: Optional[int]) -> Optional[int]:
    if named is not None:
        return max(saved or named, named)
    if from_rooms is not None and (saved is None or from_rooms > saved):
        return from_rooms
    return saved


# Chapter 1: the saved stage, or the stage of the room the run stands in if that comes later on the main line.
# In the first room of a stage with nothing done there, a stage before it ending in the same room is meant.
# `boundary_progress(floor, room)` says whether anything happened there; `next_main` is the main line.
def chapter1(tables: HistoryTables, saved: Optional[int], position: Optional[tuple], next_main: dict,
             boundary_progress: Callable) -> Optional[int]:
    nodes = tables.ch1.nodes
    stage = saved if saved in nodes else None
    if position is None:
        return stage
    room_id = tables.ch1.room_id(*position)
    here = backtrack.ch1_stage_of(tables, position[0], room_id) if room_id is not None else None
    if here in nodes and room_id == nodes[here].get("first_room_id") and not boundary_progress(*position):
        before = next((earlier for earlier, later in next_main.items() if later == here), None)
        if before is not None and nodes.get(before, {}).get("last_room_id") == room_id:
            here = before
    if here in nodes and (stage is None or tables.ch1_order.get(here, -1) > tables.ch1_order.get(stage, -1)):
        stage = here
    return stage


# The last room entry in the events, or None.
def _last_entry(events: list) -> Optional[dict]:
    return next((event for event in reversed(events) if event.get("k") == "enter_room"), None)


# Chapter 2: the latest of the saved stage, the last room entry's stage or else cleared rooms.
# Then the stage the last room belongs to, if later; in a stage's first room, only once something happened there.
# `progressed(floor, room)` says whether anything did. Returns (stage, the stage moved on from by that last step, or None).
def chapter2(tables: HistoryTables, saved: Optional[int], events: list, progressed: Callable) -> tuple:
    chapter = tables.ch2
    saved = saved if saved in chapter.nodes else None
    entry = _last_entry(events)
    named = entry.get("n") if entry and entry.get("n") in chapter.nodes else None
    stage = _later(saved, named, _furthest_cleared(chapter, events))
    if entry is None or entry.get("f") is None:
        return stage, None
    floor, number = entry.get("f"), entry.get("r")
    owner = backtrack.room_order(tables, "ch2", floor, number)
    if owner is None or owner not in chapter.nodes:
        return stage, None
    room_id = chapter.room_id(floor, number)
    at_first_room = room_id is not None and room_id == chapter.nodes[owner].get("first_room_id")
    if (not at_first_room or progressed(floor, number)) and (stage is None or owner > stage):
        return owner, stage
    return stage, None


# Chapter 3: the latest of the saved stage, the stage of the last room entry or stage change, or else cleared rooms.
def chapter3(tables: HistoryTables, saved: Optional[int], events: list) -> Optional[int]:
    chapter = tables.ch3
    named = None
    for event in reversed(events):
        if event.get("k") == "enter_room":
            named = event.get("n") if event.get("n") in chapter.nodes else None
            break
        if event.get("k") == "node":
            changed = (event.get("p") or {}).get("node_id")
            if changed in chapter.nodes:
                named = changed
            elif event.get("n") in chapter.nodes:
                named = event.get("n")
            break
    return _later(saved if saved in chapter.nodes else None, named, _furthest_cleared(chapter, events))
