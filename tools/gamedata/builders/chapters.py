# Builds the chapter node files read from the client's chapter tables.
# Each file is listed in FILES below with the function that reads its parts (see filesbuild.py).
from typing import Any, Callable, Dict, List

import configtree
import filesbuild
import recipes
from filesbuild import listed

# The sub-key the table uses for a node that has no teleport direction.
NO_DIRECTION = "0"


# {chapter point: {last room: {teleport direction: node}}}: the client's table as it is, a node list (keyed 1..n) written as an object keyed by the direction number.
def settle_map() -> Any:
    out: Dict[str, Any] = {}
    for point, rooms in sorted(configtree.load_table("XLS/chapter/chapter_settle_room_node_map.lua").items()):
        out[str(point)] = {str(room): {str(direction): node for direction, node in (nodes.items() if isinstance(nodes, dict) else enumerate(listed(nodes), 1))} for room, nodes in sorted(rooms.items())}
    return out


# The nodes the client pauses the teleport for (a node that has a direction): the point, the room before, the direction, the node, its floor and the direction the node itself names.
def settle_nodes() -> Any:
    nodes = configtree.load_table("XLS/chapter/chapter_node.lua")
    out: List[Any] = []
    for point, rooms in settle_map().items():
        for room, directions in rooms.items():
            for direction, node in directions.items():
                if direction != NO_DIRECTION:
                    row = nodes[node]
                    out.append({"point_id": int(point), "last_room_id": int(room), "tp_dir": int(direction), "node_id": node, "floor_id": row["FloorId"], "chapter_node_TpDir": row["TpDir"]})
    return out


# The chapter's point's tower: the fight id of the point names the tower.
def chapter_tower(point_id: int) -> Any:
    return configtree.load_table("XLS/chapter/chapter_point.lua")[point_id]["FightId"]


# The floors of a tower in order, as [(floor id, floor number, map id)]: the floor group lists the floors, each floor names its map.
def tower_floors(tower_id: int) -> List[Any]:
    floors = configtree.load_table("raw/tower_floor.txt")
    out = []
    for slot in listed(configtree.load_table("raw/tower.txt")[tower_id]["FloorGroup"]):
        floor_id, number = listed(slot)[:2]
        out.append((floor_id, number, listed(listed(floors[floor_id]["MapGroup"])[0])[0]))
    return out


# One connection of a room: the room and direction it leads to, whether it starts locked, and the condition that unlocks it (only when it has one).
def connection(link: Any) -> Any:
    out = {"target_room_num": link["TargetRoomNum"], "target_dir": link["TargetDir"], "locked": link["IsLocked"]}
    if link.get("UnlockCondition"):
        out["unlock_condition"] = listed(link["UnlockCondition"])
    return out


# The rooms of one map as {room number: the room's connections}: its logic (room) id, the entry and exit directions and what each direction leads to.
def map_rooms(map_id: int) -> Any:
    rooms = configtree.load_table("raw/tower_map_connect/%d.txt" % map_id)["RoomDic"]
    return {str(number): {"logic_num": room["LogicNum"], "start_dir": room["StartDir"], "end_dir": room["EndDir"],
                          "connections": {str(direction): connection(link) for direction, link in sorted(room["RoomConnectDic"].items())}}
            for number, room in sorted(rooms.items())}


# The room connections of every floor map of a tower, keyed by map id, with the floor number and the grid size of the map.
def tower_map_connect(point_id: int) -> Any:
    out = {}
    for _, number, map_id in tower_floors(chapter_tower(point_id)):
        table = configtree.load_table("raw/tower_map_connect/%d.txt" % map_id)
        out[str(map_id)] = {"_floor": number, "row": table["Row"], "column": table["Column"], "rooms": map_rooms(map_id)}
    return out


# {room id: the scene script, the scene and the map name of the room} for the rooms of a tower's maps.
def tower_room_scenes(point_id: int) -> Any:
    rooms = configtree.load_table("raw/tower_room.txt")
    out = {}
    for _, _, map_id in tower_floors(chapter_tower(point_id)):
        for room in map_rooms(map_id).values():
            row = rooms[room["logic_num"]]
            out[str(room["logic_num"])] = {"scene_logic_id": row["SceneLogicID"], "scene_id": row["SceneID"], "map_info": row["MapInfo"]}
    return dict(sorted(out.items(), key=lambda item: int(item[0])))


# The chapter node kinds: a stage (fought in the tower) and a story (played, no fight).
STAGE_NODE, STORY_NODE = 1, 2


# The room of a node's first room in the node's floor map: (room number in the map, the room's start direction); (None, None) for a node without a first room.
def first_room(point_id: int, floor_number: int, room_id: int) -> Any:
    floors = {number: map_id for _, number, map_id in tower_floors(chapter_tower(point_id))}
    for number, room in map_rooms(floors[floor_number]).items():
        if room["logic_num"] == room_id:
            return int(number), room["start_dir"]
    return None, None


# {node id: how the node is shown and what it holds}: kind, story number, floor, rooms, the node after it on the main line, and (by kind) the award and parameter of a stage or the
# story of a story node; also the node's chest group, the story shown on entering it and the map number and entry direction of its first room where the client's table has them.
def chapter_nodes(point_id: int) -> Any:
    out = {}
    for key, row in sorted(configtree.load_table("XLS/chapter/chapter_node.lua").items()):
        if row["EpisodeId"] != point_id:
            continue
        node: Dict[str, Any] = {"type": row["NodeType"], "tag": row["TagNumName"], "floor_idx": row["FloorId"], "first_room_id": row["FirstRoomId"], "last_room_id": row["LastRoomId"],
                                "next": row.get("NextMainNodeId") or row["BehindNodeId"]}
        if row["NodeType"] == STORY_NODE:
            node["story_id"] = row["Param"]
        else:
            node["award_id"] = row["AwardId"]
            node["param"] = row["Param"]
            if row.get("BoxGroupId"):
                node["box_group_id"] = row["BoxGroupId"]
            if row.get("ChapterNodeStory"):
                node["chapter_node_story"] = row["ChapterNodeStory"]
            number, direction = first_room(point_id, row["FloorId"], row["FirstRoomId"])
            if number is not None:
                node["first_room_num"], node["start_dir"] = number, direction
        if row.get("TpDir"):
            node["tp_dir"] = row["TpDir"]
        out[str(key)] = node
    return out


# {node: the story nodes between it and the next main node}: a node whose next main node is not the node right behind it walks through story nodes to get there.
def story_gaps(point_id: int) -> Any:
    nodes = configtree.load_table("XLS/chapter/chapter_node.lua")
    out = {}
    for key in chapter_nodes(point_id):
        following = nodes[int(key)].get("NextMainNodeId")
        behind, between = nodes[int(key)]["BehindNodeId"], []
        while following and behind and behind != following:
            between.append(behind)
            behind = nodes[behind]["BehindNodeId"]
        if between:
            out[key] = between
    return out


# {node: the next node of the main line}: every node on the main line (not the story nodes in a gap, not the last node, which points at itself).
def next_main_nodes(point_id: int) -> Any:
    nodes = configtree.load_table("XLS/chapter/chapter_node.lua")
    gap_nodes = {str(node) for between in story_gaps(point_id).values() for node in between}
    return {key: nodes[int(key)]["NextMainNodeId"] for key in chapter_nodes(point_id)
            if nodes[int(key)].get("NextMainNodeId") and nodes[int(key)]["NextMainNodeId"] != int(key) and key not in gap_nodes}


# The chapter whose first point is `point_id` (the main story chapter of the point).
def story_chapter(point_id: int) -> Any:
    return next(row for row in configtree.load_table("XLS/chapter/chapter.lua").values() if listed(row["Point"])[0] == point_id and row["ChapterMode"] == 1)


# The whole file of one story chapter's nodes: the chapter, its challenge chapter and hard chapter, the unlock condition, the tower, the rooms and the nodes.
def chapter_file(point_id: int) -> Any:
    chapter = story_chapter(point_id)
    challenge = configtree.load_table("XLS/chapter/chapter.lua")[chapter["DifficultyChapter"]]
    tower_id = chapter_tower(point_id)
    floors = tower_floors(tower_id)
    out: Dict[str, Any] = {"chapter_id": chapter["Id"], "point_id": point_id, "fight_id": tower_id, "difficulty_chapter_id": chapter["DifficultyChapter"], "ex_point_id": listed(challenge["Point"])[0],
                           "front_chapter_id": chapter["FrontChapterId"], "unlock_condition": listed(chapter["Condition"])[0], "room_scene": tower_room_scenes(point_id),
                           "tower_type": configtree.load_table("raw/tower.txt")[tower_id]["Type"], "floor_max": len(floors), "floor_group": [[floor, number, number] for floor, number, _ in floors],
                           "floor_maps": {str(number): map_id for _, number, map_id in floors}, "nodes": chapter_nodes(point_id), "next_main_node_id": next_main_nodes(point_id),
                           "story_gap_nodes_after": story_gaps(point_id), "map_connect": tower_map_connect(point_id), "ex_chapter_id": chapter["DifficultyChapter"],
                           "ex_chapter_unlock_condition": listed(challenge["Condition"])[0], "hard_chapter_id": chapter["HardChapter"]}
    return out


# The room connections of chapter 1 (its point's tower): {map id: {room number: the room's connections}}, one map per floor.
def chapter1_map_connect() -> Any:
    return {str(map_id): map_rooms(map_id) for _, _, map_id in tower_floors(chapter_tower(CHAPTER1_POINT))}


# {map id: [the battle tasks of the floor in task id order]} for the floors of a chapter's tower that have tasks: the task, the room (and object, joined by "&") the guide arrow points at, and the text (a language key is resolved to the English text).
def battle_tasks(point_id: int) -> Any:
    tasks = configtree.load_table("XLS/battle/battle_task.lua")
    language = recipes.language_table()
    out = {}
    for floor_id, _, map_id in tower_floors(chapter_tower(point_id)):
        rows = sorted((row for row in tasks.values() if row["Group"] == floor_id), key=lambda row: row["Id"])
        if rows:
            out[str(map_id)] = [{"task_id": row["Id"], "room_contace": "&".join(str(part) for part in listed(row.get("RoomContace") or {})) or None, "desc": language.get(str(row["Desc"]), row["Desc"])} for row in rows]
    return out


# The point of chapter 1, of chapter 2 and of chapter 3 (their story chapters' first point).
CHAPTER1_POINT, CHAPTER2_POINT, CHAPTER3_POINT = 10010100, 10020100, 10030100


# The client's value of Config.Chapter_Mode.NORMAL, which it also compares a chapter's page with when it looks for the main line chapters.
NORMAL = 1


# The unlock conditions of the main line chapters, {chapter id: [{"type": condition type, "param": its first parameter, "value": its value}]}.
# A main line chapter is one the client counts for its "current chapter" (ChapterMgr:get_mainline_chapter_id): a normal chapter on the main line page that is shown
# and is not the pre-opened copy of another chapter. The chapter's Condition lists condition ids, 0 meaning none, and the client shows the chapter as locked until all hold.
# `chapters` and `conditions` are the client's chapter.chapter and condition.condition tables.
def unlock_rows(chapters: Dict[Any, Any], conditions: Dict[Any, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for chapter_id, row in sorted(chapters.items()):
        if row.get("ChapterPage") != NORMAL or row.get("ChapterMode") != NORMAL or row.get("ShowOff") or (row.get("OriginalChapter") or 0) > 0:
            continue
        rows = []
        for condition_id in listed(row.get("Condition")):
            if condition_id:
                condition = conditions[condition_id]
                params = listed(condition.get("Param"))
                rows.append({"type": condition["Type"], "param": params[0] if params else 0, "value": condition.get("Value", 0)})
        out[str(chapter_id)] = rows
    return out


# The unlock conditions of the main line chapters from the client's tables (see unlock_rows).
def chapter_unlock_conditions() -> Any:
    return unlock_rows(configtree.load_table("XLS/chapter/chapter.lua"), configtree.load_table("XLS/condition/condition.lua"))


# The files and their parts: {file below gate/: {top-level key: reader}}; the quoted file names at the start of the lines are what build.py lists as this module's outputs.
FILES: Dict[str, Dict[str, Callable[[], Any]]] = {
    "data/chapter2_nodes.json": {"": lambda: chapter_file(CHAPTER2_POINT)},
    "data/chapter3_nodes.json": {"": lambda: chapter_file(CHAPTER3_POINT)},
    "data/room_events/chapter1_map_connect.json": {"": chapter1_map_connect},
    "data/room_events/chapter1_battle_tasks.json": {"": lambda: battle_tasks(CHAPTER1_POINT)},
    "data/room_events/chapter2_battle_tasks.json": {"": lambda: battle_tasks(CHAPTER2_POINT)},
    "data/room_events/chapter3_battle_tasks.json": {"": lambda: battle_tasks(CHAPTER3_POINT)},
    "data/chapter_settle_room_node_map.json": {"raw": settle_map, "tp_settle_nodes": settle_nodes},
    "data/chapter_unlock_conditions.json": {"conditions": chapter_unlock_conditions},
}


# Builds every file of FILES; returns how many were written.
def build() -> int:
    return filesbuild.write_files(FILES)


if __name__ == "__main__":
    print(build(), "chapter files")
