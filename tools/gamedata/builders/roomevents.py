# Builds the story chapters' room event files (gate/data/room_events/chapter<N>_room_events.json): per room, what the room's scene script holds that the server needs
# (chests, stories, the finish conditions, the monster waves). Each room is read from its scene table (raw/scene_logic/<folder>/<scene id>.txt, see scene_raw.py).
# Which rooms a chapter lists is an input kept in chapter_event_rooms.json next to build.py.
from typing import Any, Callable, Dict, List
import json
import os

import configtree
import filesbuild
from filesbuild import listed
from scene_raw import as_written

# The input list of rooms per chapter.
ROOM_LIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "chapter_event_rooms.json")
# The scene action kinds: a story is played, a treasure chest is placed, monsters are added to the room.
ACTION_STORY, ACTION_CHEST, ACTION_ADD_MONSTER = 10, 124, 8
# The scene event kind that runs when the room is entered.
EVENT_ROOM_ENTER = 1
# What a room entry says when its scene is run by the client's behaviour loader instead of a scene table (nothing is read from it).
BEHAVIOUR_SOURCE = "behavior_loader (unparsed, see raw/)"
SCENE_TABLE_SOURCE = "scene_logic_config"


# The rooms of chapter `chapter` (a number), as listed in the input file.
def chapter_rooms(chapter: int) -> List[int]:
    with open(ROOM_LIST, encoding="utf-8") as handle:
        return json.load(handle)[str(chapter)]


# The scene table of a room, or None when the room has none (its script is run by the behaviour loader).
def scene_table(room_id: int) -> Any:
    logic = configtree.load_table("raw/tower_room.txt")[room_id]["SceneLogicID"]
    if "." not in logic:
        return None
    folder, scene_id = logic.split(".", 1)
    name = "raw/scene_logic/%s/%s.txt" % (folder.lower(), scene_id)
    return configtree.load_table(name) if os.path.exists(os.path.join(configtree.WORK, name)) else None


# Walks a scene's events in order and collects every action of one kind from the event kinds `chest_events` (all kinds when None): returns (chests, stories, monster waves).
def collect(events: Any, chest_events: Any) -> Any:
    found: Dict[str, List[Any]] = {"chests": [], "stories": [], "waves": []}

    def walk(node: Any, kind: Any) -> None:
        if isinstance(node, dict):
            action = node.get("Type")
            if action == ACTION_CHEST and "TreasureChestId" in node and (chest_events is None or kind in chest_events):
                chest = {"custom_event_name": node.get("CustomEventName"), "is_can_open": node.get("IsCanOpen"), "is_play_effect_and_sound": node.get("IsPlayEffectAndSound"),
                         "pos_key": node.get("PosKey"), "rotation": node.get("Rotation"), "treasure_chest_id": node["TreasureChestId"]}
                if chest not in found["chests"]:
                    found["chests"].append(chest)
            if action == ACTION_STORY and "StoryId" in node:
                found["stories"].append(node["StoryId"])
            if action == ACTION_ADD_MONSTER and isinstance(node.get("RefreshCfg"), dict):
                found["waves"].append(node["RefreshCfg"].get("MonsterWave", 0))
            for key in sorted(node, key=lambda k: (isinstance(k, str), k)):
                walk(node[key], kind)
        elif isinstance(node, list):
            for item in node:
                walk(item, kind)

    for event in listed(events or {}):
        walk(event, event.get("Type") if isinstance(event, dict) else None)
    return found["chests"], found["stories"], found["waves"]


# One room's entry: its scene, chests, stories, finish conditions and monster waves; `all_chests` lists the chests of every event kind (else only those the room places on entry);
# `wave_kills` adds the number of monster waves the room's monster events add up to.
def room_entry(room_id: int, all_chests: bool, wave_kills: bool) -> Any:
    logic = configtree.load_table("raw/tower_room.txt")[room_id]["SceneLogicID"]
    table = scene_table(room_id)
    if table is None:
        return {"chests": [], "finish_condition_types": {}, "finish_conditions": [], "monster_wave": None, "room_id": room_id, "scene_logic_id": logic, "source": BEHAVIOUR_SOURCE, "story_ids": []}
    chests, stories, waves = collect(table.get("Events"), None if all_chests else (EVENT_ROOM_ENTER,))
    conditions = table.get("FinishiConditionDict") or {}
    entry: Dict[str, Any] = {"chests": chests}
    if wave_kills:
        entry["expected_wave_kills"] = sum(waves)
    entry.update({"finish_condition_types": {str(key): as_written(value) for key, value in sorted(conditions.items())}, "finish_conditions": [value.get("Name") for _, value in sorted(conditions.items())],
                  "monster_wave": (table.get("MonsterRefreshCfg") or {}).get("MonsterWave", 0), "room_id": room_id, "scene_logic_id": logic, "source": SCENE_TABLE_SOURCE, "story_ids": stories})
    return entry


# The whole file of one chapter: {room id: the room's entry}.
def chapter_file(chapter: int, all_chests: bool, wave_kills: bool) -> Any:
    return {str(room): room_entry(room, all_chests, wave_kills) for room in chapter_rooms(chapter)}


# The files and their parts: {file below gate/: {top-level key: reader}}; chapter 1's file lists the chests of every scene event and has no wave count (its code does not read one);
# chapters 2 and 3 list the chests a room places on entry (the others are placed by the server's own chain code) and the wave count.
FILES: Dict[str, Dict[str, Callable[[], Any]]] = {
    "data/room_events/chapter1_room_events.json": {"": lambda: chapter_file(1, True, False)},
    "data/room_events/chapter2_room_events.json": {"": lambda: chapter_file(2, False, True)},
    "data/room_events/chapter3_room_events.json": {"": lambda: chapter_file(3, False, True)},
}


# Builds every file of FILES; returns how many were written.
def build() -> int:
    return filesbuild.write_files(FILES)


if __name__ == "__main__":
    print(build(), "room event files")
