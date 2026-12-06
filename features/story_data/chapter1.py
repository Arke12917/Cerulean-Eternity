# Chapter 1's stages, floors and rooms.

import os

import gamedata
from features.story_data import files

TOWER_ID = 101              # the game's tower for chapter 1's main story
EPISODE_ID = 10010100       # the game's episode for chapter 1's main story
CHAPTER_ID = 10011          # the game's chapter number for chapter 1
FIRST_STAGE = 4             # chapter 1's first stage on its main line
# The floors (the game's map numbers) in the order the tower's floor numbers count them.
FLOOR_ORDER = [1011, 1016, 1017, 1018, 1015, 1012, 1019, 10110, 1013, 1014]
# The floor the story continues on, for each floor it moves on from.
NEXT_STORY_FLOOR = {1011: 1015, 1015: 1012, 1012: 1013, 1013: 1014}

# Each stage's floor and first and last rooms: stage -> its details.
NODE_TO_FLOOR = gamedata.table("node_to_floor")
# The game's own order of chapter 1's stages: stage -> (its kind, the stage after it). Kind 2 is a story-only one.
NODE_CHAIN = gamedata.table("chapter1_node_chain")
# The next stage on the main line, which skips the story-only stages: stage -> stage.
NEXT_MAIN_NODE_ID = {4: 5, 5: 6, 6: 7, 7: 9, 9: 11, 11: 13, 13: 14, 14: 19, 19: 20, 20: 21, 21: 24, 24: 26}
STORY_STAGE = 2             # the kind of a story-only stage in NODE_CHAIN


# The story-only stages passed between each main stage and the next: stage -> story stages, in order.
# They are walked from NODE_CHAIN, and a walk that misses the next main stage is reported.
def _story_gaps() -> dict:
    gaps_after = {}
    for stage, next_stage in NEXT_MAIN_NODE_ID.items():
        gaps = []
        current = NODE_CHAIN.get(stage, (None, None))[1]
        while current is not None and current != next_stage and NODE_CHAIN.get(current, (None, None))[0] == STORY_STAGE:
            gaps.append(current)
            current = NODE_CHAIN.get(current, (None, None))[1]
        if current != next_stage:
            print(f"[gate] WARNING: the story stages after stage {stage} end at {current}, not its next main stage "
                  f"{next_stage} (got {gaps}); the chain table may be incomplete", flush=True)
        if gaps:
            gaps_after[stage] = gaps
    return gaps_after


STORY_LINE_GAP_NODE_AFTER = _story_gaps()    # the story-only stages after each main stage
_MAP_FILE = os.path.join(files.ROOM_EVENTS_DIR, "chapter1_map_connect.json")    # chapter 1's room connections


# Chapter 1's rooms: floor -> room number -> the room's id and its doors. Empty if the file cannot be read.
def _load_rooms() -> dict:
    try:
        raw = gamedata.read_json(_MAP_FILE)
        return {
            int(floor): {
                int(number): {"logic_num": room["logic_num"],
                              "connections": {int(side): door for side, door in room.get("connections", {}).items()}}
                for number, room in rooms.items()}
            for floor, rooms in raw.items() if floor != "_comment"}
    except Exception as error:
        print(f"[gate] WARNING: could not load {_MAP_FILE}: {error}; tower navigation will be empty", flush=True)
        return {}


# The rooms whose own scene continues the chapter, so the server need not. Empty if the files cannot be read.
def _load_continue_rooms() -> set:
    try:
        return files.rooms_with_continue_event("chapter1_room_events.json")
    except Exception as error:
        print(f"[gate] WARNING: could not list chapter 1's stage-continuing rooms: {error}", flush=True)
        return set()


MAP_CONNECT = _load_rooms()                    # chapter 1's rooms and their doors
ROOMS_WITH_CONTINUE_EVENT = _load_continue_rooms()    # rooms that continue the stage themselves
