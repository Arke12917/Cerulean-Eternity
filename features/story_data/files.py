# Where the story tables' files are, and reading the room scene files.

import os
from typing import Callable, Optional

import gamedata
from features.room_scripts.kinds import Event

ROOM_EVENTS_DIR = os.path.join(gamedata.DATA_DIR, "room_events")    # room tables per chapter
SCENES_DIR = os.path.join(ROOM_EVENTS_DIR, "raw")                  # each room's scene, as the game has it


# A room scene, or None if it has no name or cannot be read.
def scene(name: Optional[str]) -> Optional[dict]:
    if not name:
        return None
    try:
        return gamedata.read_json(os.path.join(SCENES_DIR, name + ".json"))
    except Exception:
        return None


# Whether anything anywhere in a scene passes `test`.
def scene_contains(name: Optional[str], test: Callable[[dict], bool]) -> bool:
    waiting = [scene(name)]
    while waiting:
        part = waiting.pop()
        if isinstance(part, dict):
            if test(part):
                return True
            waiting.extend(part.values())
        elif isinstance(part, list):
            waiting.extend(part)
    return False


# The room ids, from a chapter's room table, whose scene has a "continue the stage" event.
def rooms_with_continue_event(table_name: str) -> set:
    found = set()
    for room_id, row in gamedata.read_json(os.path.join(ROOM_EVENTS_DIR, table_name)).items():
        room_scene = scene((row or {}).get("scene_logic_id"))
        if room_scene is None:
            continue
        events = room_scene.get("Events") or room_scene.get("events") or []
        if any(event.get("Type") == CONTINUE_EVENT for event in events):
            found.add(int(room_id))
    return found


CONTINUE_EVENT = Event.ON_CHAPTER_NODE_CONTINUE    # the room event that continues the chapter stage
