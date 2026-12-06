# Chapter 3's stages, floors and rooms, and how its floors behave when a run is picked up again.
# Several of its floors hold more than one stage, and some change shape as the story goes on.

from typing import Optional, TYPE_CHECKING

from features.room_scripts.kinds import Action
from features.story_data import chapter_file, files

if TYPE_CHECKING:
    from features.story_data.chapter_file import ChapterStory

CHAPTER_ID = 10031    # the game's chapter number for chapter 3
# Its tables, from the story file; 103 is the chapter's tower.
STORY = chapter_file.load("chapter3_nodes.json", 103)
# Reversible timelines with a "Path" change the room and can be rewound.
TIMELINE_ACTION = Action.PLAY_REVERSIBLE_TIMELINE
# Actions that swap the player's character for a scripted one.
CHARACTER_SWAP_ACTIONS = (Action.FORCED_CHANGE_CHAR, Action.CHANGE_APPOINT_CHAR)


# The stages on each floor: floor -> stages.
def _stages_by_floor(chapter: "ChapterStory") -> dict:
    floors: dict = {}
    for stage, place in chapter.node_floors.items():
        floor = place.get("scene_map")
        if floor is not None:
            floors.setdefault(floor, []).append(stage)
    return floors


# Which floors hold more than one stage, and which of those stages each of their rooms belongs to.
# A room in two stages' ranges goes to the later stage. Returns (floors, (floor, room number) -> stage).
def _room_owners(chapter: "ChapterStory") -> tuple:
    by_floor = _stages_by_floor(chapter)
    shared = frozenset(floor for floor, stages in by_floor.items() if len(stages) > 1)
    owners = {}
    for floor in shared:
        for number, room in (chapter.map_connect.get(floor, {}) or {}).items():
            room_id = (room or {}).get("logic_num")
            if room_id is None:
                continue
            owner = None
            for stage in sorted(by_floor[floor]):
                place = chapter.node_floors.get(stage) or {}
                first, last = place.get("first_room_id"), place.get("last_room_id")
                if first and last and min(first, last) <= room_id <= max(first, last):
                    owner = stage
            if owner is not None:
                owners[(floor, number)] = owner
    return shared, owners


# Whether a room's scene has an event passing `test`.
def _room_has_event(chapter: "ChapterStory", room_id: int, test) -> bool:
    name = (chapter.room_scene.get(room_id) or {}).get("scene_logic_id")
    return files.scene_contains(name, test)


# The shared floors with a room that changes shape, which a picked-up run walks again from the first room.
def _morph_floors(chapter: "ChapterStory", shared: frozenset) -> frozenset:
    # A timeline event that changes the room.
    def changes_shape(part: dict):
        return part.get("Type") == TIMELINE_ACTION and part.get("Path")

    return frozenset(
        floor for floor in shared
        if any(_room_has_event(chapter, (room or {}).get("logic_num"), changes_shape)
               for room in (chapter.map_connect.get(floor, {}) or {}).values()))


# The stages with a scripted character swap, which always start over when picked up again.
def _always_fresh(chapter: "ChapterStory") -> frozenset:
    # An event that swaps the character.
    def swaps_character(part: dict) -> bool:
        return part.get("Type") in CHARACTER_SWAP_ACTIONS

    fresh = set()
    for stage, place in chapter.node_floors.items():
        first, last = place.get("first_room_id"), place.get("last_room_id")
        if first and last and any(_room_has_event(chapter, room, swaps_character)
                                  for room in range(min(first, last), max(first, last) + 1)):
            fresh.add(stage)
    return frozenset(fresh)


# Builds one of the tables below, or reports why it could not and uses `fallback`.
def _built(what: str, build, fallback):
    try:
        return build()
    except Exception as error:
        print(f"[gate] WARNING: could not work out {what}: {error}", flush=True)
        return fallback


MULTI_NODE_FLOORS, ROOM_OWNER = _built(    # floors with several stages, and each of their rooms' stage
    "chapter 3's shared floors", lambda: _room_owners(STORY), (frozenset(), {}))
# Floors that change shape; every shared floor counts as one if they cannot be told apart.
MORPH_FLOORS = _built("chapter 3's changing floors", lambda: _morph_floors(STORY, MULTI_NODE_FLOORS),
                      MULTI_NODE_FLOORS)
# Stages with a scripted character swap, which a picked-up run starts over.
ALWAYS_FRESH_NODES = _built("chapter 3's always-restarting stages", lambda: _always_fresh(STORY), frozenset())


# The stage a room of a shared floor belongs to, or None.
def room_owner(floor: int, number: int) -> Optional[int]:
    return ROOM_OWNER.get((floor, number))
