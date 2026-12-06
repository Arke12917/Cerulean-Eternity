# Tests of the story node exit tables (features/chapter_nodes), with made-up chapters, rooms and data files.

import json
import os
import tempfile
import unittest
from unittest import mock

import support

FOLDER = tempfile.TemporaryDirectory()    # the made-up data folder
SCENES = os.path.join(FOLDER.name, "scenes")    # the made-up scene files
os.makedirs(SCENES)
for scene, content in {"A": {"Events": [{"Type": 0}]}, "B": {"Events": [{"Type": 3}]}}.items():
    with open(os.path.join(SCENES, scene + ".json"), "w", encoding="utf-8") as handle:
        json.dump(content, handle)
with open(os.path.join(FOLDER.name, "chapter_settle_room_node_map.json"), "w", encoding="utf-8") as handle:
    json.dump({"tp_settle_nodes": [
        {"point_id": 10020100, "floor_id": 1, "last_room_id": 201, "tp_dir": 2, "node_id": 8, "tag": "t8"},
        {"point_id": 10020100, "floor_id": 9, "last_room_id": 201, "tp_dir": 2, "node_id": 9, "tag": "far"},
        {"point_id": 77, "floor_id": 1, "last_room_id": 201, "tp_dir": 2, "node_id": 1, "tag": "other"}]}, handle)

# The made-up named tables the module reads.
TABLES = {"node_exit_on_fight_end": {(10, 1): {"node_id": 3, "tag": "known"}},
          "node_backtrack_rooms_manual": {4: [(10, 9)]}, "node_backtrack_removed_areas": {4: ["x"]}}
# Made-up rooms: floor 10 (chapter 1), 20 and 21 (chapter 2) and 30 (chapter 3).
MAP_CONNECT = {10: {1: {"logic_num": 101}, 2: {"logic_num": 102}, 3: {"logic_num": 103}},
               20: {1: {"logic_num": 201}, 2: {"logic_num": 202}}, 30: {1: {"logic_num": 301}}}
# The made-up room tables, with chapter 2 and 3 files of their own.
FIGHT_ROOMS = support.stub(
    "features.fight_rooms.data", MAP_CONNECT=MAP_CONNECT, FINISH_CONDITIONS={}, FINISH_STORY_END=6,
    ROOM_EVENTS={101: {"scene_logic_id": "A"}, 102: {"scene_logic_id": "B"}, 103: {}},
    CHAPTER2_FILE={"floor_maps": {"1": 20, "2": 21}, "floor_max": 2, "nodes": {
        "7": {"type": 1, "last_room_id": 202, "floor_idx": 1, "tag": "t7"},
        "8": {"type": 1, "last_room_id": 201, "floor_idx": 1, "tp_dir": 2, "tag": "t8"},
        "9": {"type": 2, "last_room_id": 201, "floor_idx": 1}, "10": {"type": 1, "floor_idx": 1}}},
    CHAPTER3_FILE={"floor_maps": {"1": 30}, "floor_max": 1, "nodes": {
        "50": {"type": 1, "last_room_id": 301, "floor_idx": 1, "tp_dir": 3, "tag": "t50"},
        "51": {"type": 1, "last_room_id": 999, "floor_idx": 1, "tp_dir": 3, "tag": "lost"}}})
# What the real modules are replaced with.
STUBS = {
    "gamedata": support.stub("gamedata", DATA_DIR=FOLDER.name, table=lambda name: TABLES[name],
                             read_json=lambda path: json.load(open(path, encoding="utf-8"))),
    "features.fight_rooms.data": FIGHT_ROOMS,
    "features.room_scripts.index": support.stub("features.room_scripts.index", FINISH_STORIES={202: 555, 301: 666},
                                                SCENES_DIR=SCENES),
    "features.story_data.chapter1": support.stub(
        "features.story_data.chapter1", FLOOR_ORDER=[10], NEXT_MAIN_NODE_ID={4: 5},
        NODE_TO_FLOOR={4: {"floor_id": 10, "first_room_id": 101, "last_room_id": 103, "tag": "a"},
                       5: {"floor_id": 10, "last_room_id": 102, "tag": "b"}, 6: {}}),
    "features.story_data.chapter2": support.stub("features.story_data.chapter2", STORY=mock.Mock(floor_order=[20, 21])),
    "features.story_data.chapter3": support.stub("features.story_data.chapter3", STORY=mock.Mock(
        next_main={1: 2}, node_floors={1: {"first_room_id": 301, "last_room_id": 305, "scene_map": 30},
                                       2: {"first_room_id": 303, "scene_map": 30}, 3: {"first_room_id": 400, "scene_map": 30}})),
}
STOOD_IN = [name for name in STUBS if name.startswith("features.")]    # the replaced feature modules
support.forget("features.chapter_nodes.data", *STOOD_IN)
with mock.patch("builtins.print"):
    data = support.import_with("features.chapter_nodes.data", STUBS)    # the module under test
support.forget("features.chapter_nodes.data", *STOOD_IN)


# The node tables.
class ChapterNodesTest(unittest.TestCase):
    # Chapter 1's last rooms give their nodes.
    def test_chapter_one_last_rooms(self):
        self.assertEqual(data.LAST_ROOM_ID_TO_NODE, {103: (4, "a"), 102: (5, "b")})

    # A chapter 2 node ends by its last room unless it ends by a door, and floors chain in order.
    def test_chapter_two(self):
        chapter = data.CHAPTER2
        self.assertEqual(chapter.next_floor, {20: 21})
        self.assertEqual(chapter.last_room_to_node, {202: (7, "t7")})
        self.assertEqual(chapter.exit_on_fight_end, {(20, 2): {"node_id": 7, "tag": "t7"}})
        self.assertEqual(chapter.door_node_ids, {8})
        self.assertEqual(chapter.door_nodes, {8: (20, 1, 2, "t8")})

    # A last room that ends with a story gets it as its finish condition, once.
    def test_story_finish_added(self):
        self.assertEqual(FIGHT_ROOMS.FINISH_CONDITIONS[202], {6: {"StoryId": 555}})

    # A door node whose last room is not on the map is left out of the door table but still counted.
    def test_chapter_three_door_nodes(self):
        self.assertEqual(data.CHAPTER3.door_nodes, {50: (30, 1, 3, "t50")})
        self.assertEqual(data.CHAPTER3.door_node_ids, {50, 51})

    # Door crossings that settle a node come from the settle file (a known chapter, a floor in range) and chapter 3's own nodes.
    def test_door_settlements(self):
        self.assertEqual(data.NODE_SETTLE_ON_TP, {(20, 1, 2): {"node_id": 8, "tag": "t8", "chapter": "ch2"},
                                                   (30, 1, 3): {"node_id": 50, "tag": "t50", "chapter": "ch3"}})
        self.assertEqual(data.NODE_SETTLE_ON_TP_NODE_IDS, {8, 50})
        self.assertEqual(data.NODE_EXIT_BY_ROOM, {})
        self.assertEqual(list(data.NODE_EXIT_BY_ROOM_CH2), [(20, 1, 2)])
        self.assertEqual(list(data.NODE_EXIT_BY_ROOM_CH3), [(30, 1, 3)])

    # Chapter 1 nodes whose last room has no finish condition get a fight end exit, unless the data file has one.
    def test_fight_end_exits(self):
        self.assertEqual(data.NODE_EXIT_ON_FIGHT_END[(10, 1)], {"node_id": 3, "tag": "known"})
        self.assertEqual(data.NODE_EXIT_ON_FIGHT_END[(10, 3)], {"node_id": 4, "tag": "a"})
        self.assertEqual(data.NODE_EXIT_ON_FIGHT_END[(10, 2)], {"node_id": 5, "tag": "b"})

    # The main chain is numbered from node 4 along the next main nodes.
    def test_chain_index(self):
        self.assertEqual(data.NODE_CHAIN_INDEX, {4: 0, 5: 1})

    # A room range leaves out rooms whose scene does nothing on first entry, unless asked to keep them.
    def test_range_rooms(self):
        self.assertEqual(data.node_logic_range_rooms(10, 101, 103), [(10, 1), (10, 3)])
        self.assertEqual(data.node_logic_range_rooms(10, 103, 101, False), [(10, 1), (10, 2), (10, 3)])
        self.assertEqual(data.node_logic_range_rooms(None, 101, 103), [])
        self.assertEqual(data.node_logic_range_rooms(10, 101, None), [])

    # Revisit rooms join the manual list and the derived one, sorted.
    def test_backtrack_rooms(self):
        self.assertEqual(data.NODE_BACKTRACK_ROOMS[4], [(10, 1), (10, 3), (10, 9)])

    # Chapter 3's later node shares a first room with the node before it only when that room lies in the earlier range.
    def test_shared_first_room(self):
        self.assertEqual(data._ch3_shared_first_room_pred(2), 1)
        self.assertIsNone(data._ch3_shared_first_room_pred(1))
        self.assertIsNone(data._ch3_shared_first_room_pred(3))


if __name__ == "__main__":
    unittest.main()
