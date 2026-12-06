# Tests of the story tables (features/story_data), with made-up chapter files.

import os
import unittest
from unittest import mock

import support

# One room scene file per name: "morph" changes shape, "swap" swaps the character, "summary" settles a stage.
SCENES = {"plain": {"Events": [{"Type": 1}]},
          "continue": {"events": [{"Type": 21}]},
          "morph": {"Events": [{"Type": 1, "Then": [{"Type": 56, "Path": "wall"}]}]},
          "swap": {"Events": [{"Type": 29}]},
          "summary": {"FinishiConditionDict": {"7": {}, "1": {}}},
          "summary_full": {"FinishiConditionDict": {"7": {"done": 1}}}}
# A chapter of two floors. Floor 900 holds stages 1 and 2, which share room 102; floor 901 holds stage 3.
CHAPTER = {
    "fight_id": "55", "point_id": 7, "floor_max": 2, "floor_maps": {"1": 900, "2": 901},
    "nodes": {"1": {"tag": "a", "floor_idx": 1, "first_room_id": 101, "last_room_id": 102},
              "2": {"tag": "b", "floor_idx": 1, "first_room_id": 102, "last_room_id": 104},
              "3": {"tag": "c", "floor_idx": 2, "first_room_id": 201, "last_room_id": 201},
              "4": {"tag": "story"}},
    "next_main_node_id": {"1": "2"}, "story_gap_nodes_after": {"1": ["4"]},
    "map_connect": {"900": {"rooms": {"1": {"logic_num": 101, "start_dir": 3, "connections": {"2": "door"}},
                                      "2": {"logic_num": 102, "start_dir": 4},
                                      "3": {"logic_num": 103}, "4": {"logic_num": 104}}},
                    "901": {"rooms": {"1": {"logic_num": 201}}}},
    "room_scene": {"101": {"scene_logic_id": "plain"}, "102": {"scene_logic_id": "summary_full"},
                   "103": {"scene_logic_id": "swap"}, "104": {"scene_logic_id": "missing"},
                   "201": {"scene_logic_id": "morph"}}}
# The other game data files, by file name.
FILES = {"story.json": CHAPTER, "chapter2_nodes.json": CHAPTER, "chapter3_nodes.json": CHAPTER,
         "chapter1_map_connect.json": {"_comment": "x", "10": {"1": {"logic_num": 5, "connections": {"3": "d"}}}},
         "chapter1_room_events.json": {"5": {"scene_logic_id": "continue"}, "6": {"scene_logic_id": "plain"},
                                       "7": {}, "8": {"scene_logic_id": "missing"}},
         "chapter2_room_events.json": {}}
TABLES = {"node_to_floor": {4: {}},    # the made-up game tables
          "chapter1_node_chain": {4: (1, 5), 5: (1, 90), 90: (2, 6)},
          "buddy_tryout_routes": {350: (32, 3201, 320101, 1001)}}


# Stands in for gamedata.read_json: the made-up file with that name.
def read_json(path):
    name = os.path.basename(path)
    if name in FILES:
        return FILES[name]
    if name[:-len(".json")] in SCENES:
        return SCENES[name[:-len(".json")]]
    raise FileNotFoundError(path)


GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=read_json, table=TABLES.__getitem__)    # no game files
ROUTES = {"features.experience_tasks.experience": 1, "features.story_data.sidestory": 2, "features.story_data.storychap": 3,
          "features.hard_mode.hardmode": 4}    # one made-up stage per route module
# What the real modules are replaced with.
STUBS = {"gamedata": GAMEDATA,
         "features.trial_of_prophecy.trial": support.stub("trial", routes=lambda: {18: "trial"}),
         "features.forsaken_eternity.rules": support.stub("f", mobius_routes=lambda: {5: "mobius"}),
         "features.ponder_maze.rules": support.stub("p", routes=lambda: {6: "ponder"}),
         "features.minesweeper.rules": support.stub("m", routes=lambda: {1: "mines"}),
         "features.multiverse.rules": support.stub("w", routes=lambda: {11: "weekly"})}
for module, stage in ROUTES.items():
    STUBS[module] = support.stub(module, routes=lambda stage=stage, module=module: {stage: module.rpartition(".")[2]},
                                 ex_routes=lambda: {30: "later chapter"})
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.story_data." + name for name in ("files", "chapter_file", "chapter1", "chapter2",
                                                      "chapter3", "routes")]
STOOD_IN = [name for name in STUBS if name.startswith("features.")]    # the replaced feature modules
support.forget(*MODULES, *STOOD_IN)
with mock.patch("builtins.print") as PRINTED:    # catches the warnings printed while loading
    chapter1 = support.import_with("features.story_data.chapter1", STUBS)
    chapter2 = support.import_with("features.story_data.chapter2", STUBS)
    chapter3 = support.import_with("features.story_data.chapter3", STUBS)
    routes = support.import_with("features.story_data.routes", STUBS)
files = chapter2.files                 # the ones the chapters use
chapter_file = chapter2.chapter_file    # reads the chapter files
support.forget(*MODULES, *STOOD_IN)


# Reading scene files.
class FilesTest(unittest.TestCase):
    # Missing names and files give None; the search looks at every depth.
    def test_scenes(self):
        self.assertIsNone(files.scene(None))
        self.assertIsNone(files.scene("missing"))
        self.assertTrue(files.scene_contains("morph", lambda part: part.get("Type") == 56))
        self.assertFalse(files.scene_contains("plain", lambda part: part.get("Type") == 56))

    # Only rooms whose scene continues the chapter are listed.
    def test_continue_rooms(self):
        self.assertEqual(files.rooms_with_continue_event("chapter1_room_events.json"), {5})


# Chapter 1.
class Chapter1Test(unittest.TestCase):
    # Rooms load with numbered doors; the file's note is skipped.
    def test_tables(self):
        self.assertEqual(chapter1.MAP_CONNECT, {10: {1: {"logic_num": 5, "connections": {3: "d"}}}})
        self.assertEqual(chapter1.ROOMS_WITH_CONTINUE_EVENT, {5})

    # Story stages between main stages are walked from the chain, and a broken walk is reported.
    def test_story_gaps(self):
        with mock.patch.object(chapter1, "NEXT_MAIN_NODE_ID", {4: 5, 5: 6}), mock.patch("builtins.print") as printed:
            self.assertEqual(chapter1._story_gaps(), {5: [90]})
        printed.assert_not_called()
        with mock.patch.object(chapter1, "NEXT_MAIN_NODE_ID", {5: 7}), mock.patch("builtins.print") as printed:
            self.assertEqual(chapter1._story_gaps(), {5: [90]})
        self.assertIn("incomplete", printed.call_args.args[0])

    # Unreadable files leave the tables empty with a warning.
    def test_failures(self):
        with mock.patch.object(chapter1.gamedata, "read_json", side_effect=OSError("gone")), \
                mock.patch.object(chapter1.files, "rooms_with_continue_event", side_effect=OSError("gone")), \
                mock.patch("builtins.print") as printed:
            self.assertEqual((chapter1._load_rooms(), chapter1._load_continue_rooms(),
                              chapter2._load_continue_rooms()), ({}, set(), set()))
        self.assertEqual(printed.call_count, 3)


# The chapter 2 and 3 file layout.
class ChapterFileTest(unittest.TestCase):
    # Rooms, floors and each stage's place come from the file.
    def test_load(self):
        story = chapter_file.load("story.json", 102)
        self.assertEqual((story.fight_id, story.point_id, story.floor_order), (55, 7, [900, 901]))
        self.assertEqual((story.next_main, story.gap_after), ({1: 2}, {1: [4]}))
        self.assertEqual(story.map_connect[900][1], {"logic_num": 101, "start_dir": 3, "end_dir": 0,
                                                     "connections": {2: "door"}})
        self.assertEqual(story.floors[900], {1: 101, 2: 102, 3: 103, 4: 104})
        self.assertEqual(story.room_numbers[900][102], 2)
        self.assertEqual(sorted(story.node_floors), [1, 2, 3])
        self.assertEqual(story.node_floors[2], {"tag": "b", "floor_idx": 1, "scene_map": 900, "first_room_id": 102,
                                                "last_room_id": 104, "first_room_num": 2, "start_dir": 4,
                                                "is_story": False})

    # A stage whose first room is not on its floor has no room number.
    def test_unknown_room(self):
        places = chapter_file._node_floors({1: {"floor_idx": 1, "first_room_id": 9}, 2: {"floor_idx": 5}},
                                           [900], {}, {})
        self.assertEqual((places[1]["first_room_num"], places[1]["start_dir"], list(places)), (None, 0, [1]))

    # A missing file gives an empty chapter with the usual tower.
    def test_missing(self):
        with mock.patch("builtins.print") as printed:
            story = chapter_file.load("none.json", 102)
        self.assertEqual((story.fight_id, story.nodes, story.floor_order, story.point_id), (102, {}, [], 0))
        printed.assert_called_once()


# Chapter 2's retry rooms and chapter 3's floors.
class ChapterRulesTest(unittest.TestCase):
    # The retry rule is off; switched on, stage 2 would restart in its second room.
    def test_retry_rooms(self):
        self.assertEqual(chapter2.RETRY_ROOMS, {})
        self.assertEqual(chapter2.retry_rooms(chapter2.STORY), {2: 3})

    # Finish conditions are read from a table or a list; an empty entry in a table does not count.
    def test_summary(self):
        self.assertFalse(chapter2._has_summary(None))
        self.assertFalse(chapter2._has_summary(SCENES["summary"]))
        self.assertTrue(chapter2._has_summary({"FinishiConditionDict": [0, 0, 0, 0, 0, 0, {}]}))
        self.assertFalse(chapter2._has_summary({"FinishiConditionDict": [0]}))

    # Shared floors give each room to the later stage covering it; scenes decide the floor and stage kinds.
    def test_chapter3(self):
        self.assertEqual(chapter3.MULTI_NODE_FLOORS, frozenset({900}))
        self.assertEqual((chapter3.room_owner(900, 1), chapter3.room_owner(900, 2), chapter3.room_owner(901, 1)),
                         (1, 2, None))
        self.assertEqual(chapter3.MORPH_FLOORS, frozenset())
        self.assertEqual(chapter3._morph_floors(chapter3.STORY, frozenset({901})), frozenset({901}))
        self.assertEqual(chapter3.ALWAYS_FRESH_NODES, frozenset({2}))

    # A table that cannot be built falls back with a warning.
    def test_fallback(self):
        with mock.patch("builtins.print") as printed:
            self.assertEqual(chapter3._built("x", lambda: {}["missing"], "fallback"), "fallback")
        printed.assert_called_once()


# The stage routes.
class RoutesTest(unittest.TestCase):
    # EX stages get fresh star goals; try-outs name the character; later route tables win.
    def test_routes(self):
        stage = routes.EX[10010113]
        self.assertEqual(stage["star_conditions"], [{"condition_id": 4, "task_type": 1, "arg": [1, 0]},
                                                    {"condition_id": 6, "task_type": 4, "arg": [180, 0]},
                                                    {"condition_id": 5, "task_type": 4, "arg": [120, 0]}])
        self.assertIsNot(stage["star_conditions"], routes.EX[10020111]["star_conditions"])
        self.assertEqual(routes.EX[30], "later chapter")
        self.assertEqual(routes.BUDDY_TRYOUT[350], {"tower_id": 32, "fight_id": 32, "floor_id": 3201,
                                                    "room_num": 1, "room_id": 320101, "buddy_id": 1001})
        self.assertEqual((routes.WEEKLY, routes.TRIAL), ({11: "weekly"}, {18: "trial"}))
        self.assertEqual(routes.INDEPENDENT, {1: "mines", 2: "sidestory", 4: "hardmode", 3: "storychap",
                                              5: "mobius", 6: "ponder"})


if __name__ == "__main__":
    unittest.main()
