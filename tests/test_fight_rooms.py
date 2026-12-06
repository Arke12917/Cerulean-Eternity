# Tests of the chapter 1 to 3 room tables (features/fight_rooms), with made-up data files.

import json
import os
import tempfile
import unittest
from unittest import mock

import support

# The made-up data files, by their path in the data folder. Floor 10 holds stages 4 and 5, which share room 102.
FILES = {
    "room_events/raw/Sc1.101.json": {"MonsterCountInfo": {"MonsterCount": 3}},
    "room_events/raw/Sc1.102.json": {"MonsterCountInfo": {}},
    "room_events/raw/notes.txt": {},
    "episode_box_awards.json": {"7": [{"id": 1, "count": 2}], "8": []},
    "room_events/chapter1_map_connect.json": {"_comment": "x", "10": {
        "1": {"logic_num": 101, "start_dir": 2, "connections": {"3": "door"}}, "2": {"logic_num": 102},
        "3": {"logic_num": None}}},
    "chapter2_nodes.json": {"map_connect": {"20": {"rooms": {"1": {"logic_num": 201}, "2": {"logic_num": 202}}}},
                            "room_scene": {"201": {"scene_logic_id": "a"}}, "floor_maps": {"1": 20},
                            "nodes": {"200": {"floor_idx": 1, "first_room_id": 201}, "300": {}}},
    "chapter3_nodes.json": {},
    "room_events/chapter1_room_events.json": {"101": {"finish_condition_types": {"1": {}}}},
    "room_events/chapter2_room_events.json": {"201": {"finish_condition_types": None}},
    "room_events/chapter3_room_events.json": {},
}
FOLDER = tempfile.TemporaryDirectory()    # the made-up data folder
for name, content in FILES.items():
    path = os.path.join(FOLDER.name, *name.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(content, handle)


# Stands in for gamedata.read_json, reading the made-up files.
def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# Made-up story tables: chapter 1's stages 4 and 5 on floor 10, and chapter 2's stage 200 ending in room 202.
CHAPTER1 = support.stub("features.story_data.chapter1", NODE_TO_FLOOR={
    4: {"floor_id": 10, "first_room_id": 101, "last_room_id": 102},
    5: {"floor_id": 10, "first_room_id": 102, "last_room_id": 102}, 6: {}})
# Chapter 2's made-up stage places.
CHAPTER2 = support.stub("features.story_data.chapter2", STORY=mock.Mock(node_floors={
    200: {"scene_map": 20, "last_room_id": 202}, 201: {"scene_map": 20, "last_room_id": 999}, 202: {"scene_map": 20}}))
# What the real modules are replaced with.
STUBS = {"gamedata": support.stub("gamedata", DATA_DIR=FOLDER.name, read_json=read_json, table=lambda name: {5: 6}),
         "features.story_data.chapter1": CHAPTER1, "features.story_data.chapter2": CHAPTER2}
STOOD_IN = ["features.story_data.chapter1", "features.story_data.chapter2"]    # the replaced feature modules
support.forget("features.fight_rooms.data", *STOOD_IN)
with mock.patch("builtins.print"):
    data = support.import_with("features.fight_rooms.data", STUBS)    # the module under test
support.forget("features.fight_rooms.data", *STOOD_IN)


# The room tables.
class RoomTablesTest(unittest.TestCase):
    # Monsters are counted from the scene files; empty chests are left out.
    def test_counts_and_chests(self):
        self.assertEqual((data.MONSTER_TOTALS, data.CHEST_AWARDS), ({101: 3}, {7: [{"id": 1, "count": 2}]}))

    # Chapter 2's floors join chapter 1's, with its scenes and where its stages are played.
    def test_rooms(self):
        self.assertEqual(data.MAP_CONNECT[10][1], {"logic_num": 101, "start_dir": 2, "end_dir": 0,
                                                   "connections": {3: "door"}})
        self.assertEqual(sorted(data.MAP_CONNECT), [10, 20])
        self.assertEqual((data.CHAPTER2_SCENES, data.CHAPTER2_STAGE_FLOORS),
                         ({201: {"scene_logic_id": "a"}}, {200: (1, 20, 201)}))
        self.assertEqual(data.ROOM_EVENTS[101], {"finish_condition_types": {"1": {}}})
        self.assertEqual(data.FINISH_CONDITIONS, {101: {1: {}}, 201: {}})

    # A room in two stages' ranges goes to the later stage; floors with one stage have no owners.
    def test_owners(self):
        self.assertEqual((data.CH1_OWNERS, data.CH2_OWNERS), ({(10, 1): 4, (10, 2): 5}, {}))

    # A stage's last room is found by its id, or not at all.
    def test_last_room(self):
        self.assertEqual([data.ch2_last_room(stage) for stage in (200, 201, 202, 203)], [(20, 2), None, None, None])

    # Missing files leave tables empty with warnings; without the chest file only the first chest is known.
    def test_missing_files(self):
        with mock.patch.object(data.gamedata, "read_json", side_effect=OSError("gone")), \
                mock.patch.object(data.os, "listdir", side_effect=OSError("gone")), \
                mock.patch("builtins.print") as printed:
            self.assertEqual(list(data._chest_awards()), [10102])
            self.assertEqual((data._monster_totals(), data._story_chapter("a.json", 2), data._room_tables()),
                             ({}, ({}, {}, {}), ({}, {})))
        self.assertGreaterEqual(printed.call_count, 6)
        with mock.patch.object(data, "MAP_CONNECT", {}), mock.patch.object(data.story_ch1, "NODE_TO_FLOOR", None), \
                mock.patch("builtins.print"):
            self.assertEqual(data._both_owners(), ({}, {}))


if __name__ == "__main__":
    unittest.main()
