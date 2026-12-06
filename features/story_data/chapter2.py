# Chapter 2's stages, floors and rooms.

from features.story_data import chapter_file, files

CHAPTER_ID = 10021    # the game's chapter number for chapter 2
# Its tables, from the story file; 102 is the chapter's tower.
STORY = chapter_file.load("chapter2_nodes.json", 102)
# Rooms whose "stage finished" report can arrive before the player has really cleared the stage.
PREMATURE_FINISH_ROOMS = {1215}
# The game's "story begins" room finish condition, which starts a stage's closing story.
SUMMARY_CONDITION = 7    # a room that declares it settles a stage
# Stage -> the room a retry starts in, instead of the stage's first. Switched off for now (on the list to check).
RETRY_ROOMS: dict = {}


# Whether a room scene finishes a stage through SUMMARY_CONDITION. The conditions are a table or a list.
def _has_summary(room_scene) -> bool:
    conditions = room_scene.get("FinishiConditionDict") if room_scene else None    # the game's spelling
    if isinstance(conditions, dict):
        return bool(conditions.get(str(SUMMARY_CONDITION)) or conditions.get(SUMMARY_CONDITION))
    if isinstance(conditions, list) and len(conditions) >= SUMMARY_CONDITION:
        return isinstance(conditions[SUMMARY_CONDITION - 1], dict)
    return False


# The retry rooms RETRY_ROOMS would hold when switched on: for a stage that starts in another stage's last room.
# If that room settles the earlier stage, a retry would start in the stage's second room.
def retry_rooms(chapter) -> dict:
    last_rooms = {node.get("last_room_id") for node in chapter.nodes.values() if node.get("last_room_id")}
    rooms = {}
    for stage, place in chapter.node_floors.items():
        first, last = place.get("first_room_id"), place.get("last_room_id")
        if not (first and last and first in last_rooms and first != last):
            continue
        name = (chapter.room_scene.get(first) or {}).get("scene_logic_id")
        if not _has_summary(files.scene(name)):
            continue
        floor = place.get("scene_map")
        stage_rooms = sorted(room for room in chapter.floors.get(floor, {}).values() if first <= room <= last)
        if len(stage_rooms) >= 2:
            number = chapter.room_numbers.get(floor, {}).get(stage_rooms[1])
            if number is not None:
                rooms[stage] = number
    return rooms


# The rooms whose own scene continues the chapter, so the server need not. Empty if the files cannot be read.
def _load_continue_rooms() -> set:
    try:
        return files.rooms_with_continue_event("chapter2_room_events.json")
    except Exception as error:
        print(f"[gate] WARNING: could not list chapter 2's stage-continuing rooms: {error}", flush=True)
        return set()


ROOMS_WITH_CONTINUE_EVENT = _load_continue_rooms()    # rooms that continue the stage themselves
