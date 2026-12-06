# How a story node of chapters 1 to 3 ends in a fight: the finished room, fight end or door crossing that settles it.
# It also lists the rooms to revisit. All of it is built at startup from the chapters' node tables and the rooms' scenes.
# Building the chapter 2 and 3 tables also adds the story finish conditions of their last rooms to the rooms' finish conditions.

from typing import Optional
import os

import gamedata
from features.fight_rooms import data as fight_rooms
from features.room_scripts import index as room_index
from features.story_data import chapter1 as story_ch1, chapter2 as story_ch2, chapter3 as story_ch3

_NODE_ENDS_BY_ROOM = 1    # a node of this type in a chapter file ends when its last room is finished

# Chapter 1: the node each last room ends, as (node, tag).
LAST_ROOM_ID_TO_NODE = {
    info["last_room_id"]: (node_id, info["tag"])
    for node_id, info in story_ch1.NODE_TO_FLOOR.items()
    if info.get("last_room_id") is not None
}


# The room number of the room `logic_num` on the scene map `scene_map`, or None when the map has no such room.
def _room_number(scene_map: int, logic_num: int):
    return next((number for number, room in fight_rooms.MAP_CONNECT.get(scene_map, {}).items()
                 if room.get("logic_num") == logic_num), None)


# The tables of one chapter, filled by `_wire_chapter`.
class ChapterExits:
    # Starts empty, so a chapter whose file cannot be read keeps what was built before the failure.
    def __init__(self) -> None:
        self.next_floor: dict = {}         # a floor's scene map -> the next floor's
        self.last_room_to_node: dict = {}  # the last room of a node -> (node, tag), for nodes that end when the room is finished
        self.exit_on_fight_end: dict = {}  # (scene map, room number) -> the node a won fight there ends
        self.door_nodes: dict = {}         # node -> (scene map, room number, door direction, tag), for nodes that end by crossing a door
        self.door_node_ids: set = set()   # every node that ends by a door, even one whose last room is missing from the map


# Fills `exits` from the chapter file `chapter`, labelled `label` in messages, and returns how many story finishes it added.
# A node that ends by a door crossing is kept apart from the others, as it is settled when the door is crossed.
# A last room that ends with a story gets that story as its finish condition when it has none.
def _wire_chapter(chapter: dict, label: str, exits: ChapterExits) -> list:
    scene_maps = [int(chapter["floor_maps"][str(floor)]) for floor in range(1, int(chapter.get("floor_max", 4)) + 1)]
    for floor in range(len(scene_maps) - 1):
        exits.next_floor[scene_maps[floor]] = scene_maps[floor + 1]
    for key, node in chapter.get("nodes", {}).items():
        if node.get("type") != _NODE_ENDS_BY_ROOM:
            continue
        last_room = node.get("last_room_id")
        floor_index = node.get("floor_idx", 0)
        if not last_room or not (1 <= floor_index <= len(scene_maps)):
            continue
        scene_map = scene_maps[floor_index - 1]
        node_id, tag = int(key), node.get("tag")
        room_number = _room_number(scene_map, last_room)
        if node.get("tp_dir"):
            exits.door_node_ids.add(node_id)
            if room_number is not None:
                exits.door_nodes[node_id] = (scene_map, room_number, int(node["tp_dir"]), tag)
            else:
                print(f"[fs] WARNING: {label} node {node_id} ({tag}) TpDir LastRoomId "
                      f"{last_room} not in folded map_connect for {scene_map} -- skipped")
            continue
        exits.last_room_to_node[last_room] = (node_id, tag)
        if room_number is not None:
            exits.exit_on_fight_end[(scene_map, room_number)] = {"node_id": node_id, "tag": tag}
        else:
            print(f"[fs] WARNING: {label} node {node_id} ({tag}) LastRoomId {last_room} "
                  f"not found in folded map_connect for scene_map {scene_map} -- "
                  f"its fight_end-driven exit cannot be wired")
    merged = []
    for room, story in room_index.FINISH_STORIES.items():
        if room in exits.last_room_to_node and not fight_rooms.FINISH_CONDITIONS.get(room):
            fight_rooms.FINISH_CONDITIONS[room] = {fight_rooms.FINISH_STORY_END: {"StoryId": story}}
            merged.append((room, story))
    print(f"[fs] STARTUP: {label} node-exit wiring -- {len(exits.door_node_ids)} TpDir exits, "
          f"{len(exits.last_room_to_node)} room-finish exits, "
          f"{len(exits.exit_on_fight_end)} fight_end entries, "
          f"{len(exits.next_floor)} floor-advance edges"
          + (f", {len(merged)} story-end finish(es) derived {merged}" if merged else ""))
    return merged


# Builds the exits of the chapter file `chapter`, or leaves what was built before a failure, which is logged.
def _chapter_exits(chapter: dict, label: str) -> ChapterExits:
    exits = ChapterExits()
    try:
        _wire_chapter(chapter, label, exits)
    except Exception as error:
        print(f"[fs] WARNING: could not build {label} node-exit tables: {error}")
    return exits


# Chapter 2's node exits, built from its file.
CHAPTER2 = _chapter_exits(fight_rooms.CHAPTER2_FILE, "Chapter 2")
# Chapter 3's node exits, built from its file.
CHAPTER3 = _chapter_exits(fight_rooms.CHAPTER3_FILE, "Chapter 3")

_SETTLE_FILE = os.path.join(gamedata.DATA_DIR, "chapter_settle_room_node_map.json")    # the nodes that settle when a door is crossed
# The stage that holds a chapter's nodes -> the chapter's label and its floors' scene maps in order.
_CHAPTER_OF_STAGE = {10010100: ("ch1", story_ch1.FLOOR_ORDER), 10020100: ("ch2", story_ch2.STORY.floor_order)}


# The door crossings that settle a node: (scene map, room number, door direction) -> {node_id, tag, chapter}.
# Chapters 1 and 2 are read from the settle file, and chapter 3's come from its own file.
def _door_settlements() -> dict:
    settle = {}
    try:
        for row in gamedata.read_json(_SETTLE_FILE).get("tp_settle_nodes", []):
            meta = _CHAPTER_OF_STAGE.get(int(row["point_id"]))
            if meta is None:
                continue
            label, order = meta
            floor = int(row["floor_id"])
            if not (1 <= floor <= len(order)):
                print(f"[fs] WARNING: NODE_SETTLE_ON_TP {row['tag']} floor_id {floor} "
                      f"out of range for {label} -- skipped")
                continue
            scene_map = order[floor - 1]
            last_room = int(row["last_room_id"])
            room_number = _room_number(scene_map, last_room)
            if room_number is None:
                print(f"[fs] WARNING: NODE_SETTLE_ON_TP {row['tag']} LastRoomId "
                      f"{last_room} not in folded map_connect for scene_map {scene_map} -- skipped")
                continue
            settle[(scene_map, room_number, int(row["tp_dir"]))] = {
                "node_id": int(row["node_id"]), "tag": row["tag"], "chapter": label,
            }
        print(f"[fs] STARTUP: NODE_SETTLE_ON_TP -- {len(settle)} TpDir "
              f"node(s) from {os.path.basename(_SETTLE_FILE)}: "
              f"{sorted(v['tag'] for v in settle.values())}")
    except Exception as error:
        print(f"[fs] WARNING: could not build NODE_SETTLE_ON_TP from {_SETTLE_FILE}: "
              f"{error} -- TpDir nodes will have no settle trigger")
    try:
        for node_id, (scene_map, room_number, door, tag) in CHAPTER3.door_nodes.items():
            settle[(scene_map, room_number, door)] = {"node_id": node_id, "tag": tag, "chapter": "ch3"}
        if CHAPTER3.door_nodes:
            print(f"[fs] STARTUP: +{len(CHAPTER3.door_nodes)} Chapter 3 TpDir node(s) "
                  f"into NODE_SETTLE_ON_TP: {sorted(v[3] for v in CHAPTER3.door_nodes.values())}")
    except Exception as error:
        print(f"[fs] WARNING: could not add ch3 rows to NODE_SETTLE_ON_TP: {error}")
    return settle


NODE_SETTLE_ON_TP = _door_settlements()    # the door crossing that settles each such node
NODE_SETTLE_ON_TP_NODE_IDS = {v["node_id"] for v in NODE_SETTLE_ON_TP.values()}    # the nodes that settle by a door crossing


# The settling door crossings of one chapter, labelled "ch1", "ch2" or "ch3".
def _settlements_of(label: str) -> dict:
    return {key: value for key, value in NODE_SETTLE_ON_TP.items() if value["chapter"] == label}


NODE_EXIT_BY_ROOM = _settlements_of("ch1")        # chapter 1's, which the fight checks when a door is crossed
NODE_EXIT_BY_ROOM_CH2 = _settlements_of("ch2")    # chapter 2's
NODE_EXIT_BY_ROOM_CH3 = _settlements_of("ch3")    # chapter 3's

# The two sources of chapter 2's door nodes must agree, or one copy of the config is stale.
if CHAPTER2.door_node_ids != {v["node_id"] for v in NODE_EXIT_BY_ROOM_CH2.values()}:
    print(f"[fs] WARNING: ch2 TpDir-node mismatch -- chapter2_nodes.json says "
          f"{sorted(CHAPTER2.door_node_ids)}, chapter_settle_room_node_map.json says "
          f"{sorted({v['node_id'] for v in NODE_EXIT_BY_ROOM_CH2.values()})} -- one copy is stale")

# Chapter 1: (scene map, room number) -> the node a won fight there ends.
# The data file lists some, and the rest are derived below.
NODE_EXIT_ON_FIGHT_END = gamedata.table("node_exit_on_fight_end")


# Adds the chapter 1 nodes whose last room has no finish condition to NODE_EXIT_ON_FIGHT_END, as ending when its fight is won.
# They are not confirmed on a device yet, so each is logged.
def _auto_wire_fight_ends() -> None:
    for node_id, info in story_ch1.NODE_TO_FLOOR.items():
        last_room, floor = info.get("last_room_id"), info.get("floor_id")
        if last_room is None or floor is None or fight_rooms.FINISH_CONDITIONS.get(last_room):
            continue
        room_number = _room_number(floor, last_room)
        if room_number is None:
            print(f"[fs] WARNING: node {node_id} ({info['tag']})'s LastRoomId "
                  f"{last_room} has no declared finish conditions but has no "
                  f"CHAPTER1_MAP_CONNECT[{floor}] entry either -- cannot auto-wire "
                  f"its NODE_EXIT_ON_FIGHT_END exit")
            continue
        key = (floor, room_number)
        if key in NODE_EXIT_ON_FIGHT_END:
            continue
        NODE_EXIT_ON_FIGHT_END[key] = {"node_id": node_id, "tag": info["tag"]}
        print(f"[fs] auto-wired NODE_EXIT_ON_FIGHT_END{key} -> node {node_id} "
              f"({info['tag']}) -- room {last_room} has no declared finish "
              f"conditions for the derived tracker to check -- NOT YET live-confirmed, "
              f"watch the first real run through this node")


_auto_wire_fight_ends()


# Chapter 1's main nodes in order, as node -> its place in the run: the chain starts at node 4 and follows the next main node.
def _chain_index() -> dict:
    index, node = {}, 4
    while node is not None:
        index[node] = len(index)
        node = story_ch1.NEXT_MAIN_NODE_ID.get(node)
    return index


NODE_CHAIN_INDEX = _chain_index()    # how far along chapter 1's main chain each node is, to order them

_NODE_BACKTRACK_ROOMS_MANUAL = gamedata.table("node_backtrack_rooms_manual")    # node -> rooms to revisit that the scenes cannot tell


# The scenes that have an event of type 0 (what happens on first entering), by scene name.
def _scenes_with_on_first_enter() -> set:
    scenes = set()
    try:
        for name in os.listdir(room_index.SCENES_DIR):
            if not name.endswith(".json"):
                continue
            try:
                config = gamedata.read_json(os.path.join(room_index.SCENES_DIR, name))
            except Exception:
                continue
            for event in (config.get("Events") or config.get("events") or []):
                if event.get("Type") == 0:
                    scenes.add(name[:-5])
                    break
    except Exception:
        pass
    return scenes


_ON_FIRST_ENTER_SCENES = _scenes_with_on_first_enter()    # the scenes a first entry does something in


# The rooms of floor `floor_id` whose logic number lies between `first_room_id` and `last_room_id`, as (floor, room number).
# With `require_on_first_enter` a room whose scene does nothing on first entry is left out, as there is nothing to redo in it.
def node_logic_range_rooms(floor_id: int, first_room_id: int, last_room_id: int, require_on_first_enter: bool = True) -> list:
    if floor_id is None or first_room_id is None or last_room_id is None:
        return []
    low, high = min(first_room_id, last_room_id), max(first_room_id, last_room_id)
    rooms = []
    for number, room in fight_rooms.MAP_CONNECT.get(floor_id, {}).items():
        logic_num = room.get("logic_num")
        if logic_num is None or not (low <= logic_num <= high):
            continue
        if require_on_first_enter:
            events = fight_rooms.ROOM_EVENTS.get(int(logic_num))
            scene = events.get("scene_logic_id") if events else None
            if scene is not None and scene not in _ON_FIRST_ENTER_SCENES:
                continue
        rooms.append((floor_id, number))
    return rooms


# Chapter 1: node -> the rooms its range covers, which a revisit of the node must redo.
def _derived_backtrack_rooms() -> dict:
    derived = {}
    for node_id, info in story_ch1.NODE_TO_FLOOR.items():
        rooms = node_logic_range_rooms(info.get("floor_id"), info.get("first_room_id"), info.get("last_room_id"))
        if rooms:
            derived[node_id] = rooms
    return derived


_NODE_BACKTRACK_ROOMS_DERIVED = _derived_backtrack_rooms()    # the rooms found from the nodes' room ranges


# The node before `node_id` in chapter 3's main chain when `node_id` starts in a room inside that node's own range, else None.
# Those two nodes share a first room, so entering the later one is not a new start.
def _ch3_shared_first_room_pred(node_id) -> Optional[int]:
    predecessor = next((p for p, following in story_ch3.STORY.next_main.items() if following == node_id), None)
    if predecessor is None:
        return None
    node = story_ch3.STORY.node_floors.get(node_id) or {}
    previous = story_ch3.STORY.node_floors.get(predecessor) or {}
    first = node.get("first_room_id")
    previous_first, previous_last = previous.get("first_room_id"), previous.get("last_room_id")
    if (first and previous_first and previous_last and previous.get("scene_map") == node.get("scene_map")
            and min(previous_first, previous_last) <= first <= max(previous_first, previous_last)):
        return predecessor
    return None


# Node -> every room a revisit must redo: the manual list and the derived one together, sorted.
NODE_BACKTRACK_ROOMS = {
    node_id: sorted(set(_NODE_BACKTRACK_ROOMS_MANUAL.get(node_id, [])) | set(_NODE_BACKTRACK_ROOMS_DERIVED.get(node_id, [])))
    for node_id in set(_NODE_BACKTRACK_ROOMS_MANUAL) | set(_NODE_BACKTRACK_ROOMS_DERIVED)
}

print("[fs] STARTUP: NODE_BACKTRACK_ROOMS -- "
      f"{len(_NODE_BACKTRACK_ROOMS_MANUAL)} manual node(s), "
      f"{len(_NODE_BACKTRACK_ROOMS_DERIVED)} derived, "
      f"{len(NODE_BACKTRACK_ROOMS)} total ("
      + ", ".join(f"{node}:{len(NODE_BACKTRACK_ROOMS[node])}" for node in sorted(NODE_BACKTRACK_ROOMS)) + ")")

# Node -> the areas a revisit removes again (from the data file).
NODE_BACKTRACK_REMOVED_AREAS = gamedata.table("node_backtrack_removed_areas")

# Node -> the least god skill level the player has once the node is finished, as the story gives the skill by then.
# Node 6 is the first to give it, and node 11 the second.
NODE_MIN_GOD_SKILL_LEVEL_ON_FINISH = {
    6: 1,
    11: 2,
}
