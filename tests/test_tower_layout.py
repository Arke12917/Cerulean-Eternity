# Tests of the tower the game receives for a side-story stage and a story chapter, built from made-up floors.

import unittest
from unittest import mock

import support

# The door table of a room that leads to room `target`, through the door 1.
def doors(target):
    return {"1": {"target_room_num": target, "target_dir": 1, "locked": False}}


# The made-up floor: rooms 1 and 2 are joined, and room 9 is an internal room of a maze, which the game must not be told about.
FLOOR = {"map_id": 3011, "floor_idx": 1, "start_room_num": 1, "rooms": {
    "1": {"room_id": 301101, "room_type": 0, "scene_logic": "", "connections": doors(2)},
    "2": {"room_id": 301102, "room_type": 0, "scene_logic": "", "connections": doors(1)},
    "9": {"room_id": 301199, "room_type": 0, "scene_logic": "", "connections": {}, "maze_origin": 1}}}
# What every game data file reads as: one side-story stage, one story chapter with one node, and no choice NPCs.
DATA = {"stages": {"31": {"tower_id": 301, "floors": [FLOOR]}}, "god_npc_default": 3001000, "choose_npcs": {}, "npcs": {},
        "chapters": {"50": {"chapter_id": 5, "tower_id": 302, "floors": [FLOOR],
                            "nodes": {"601": {"node_id": 601, "pre": [], "floor_idx": 1, "first_room_id": 0}}}}}
# The modules under test, which are rebuilt around the made-up data and dropped afterwards.
MODULES = ("features.story_data.sidestory", "features.story_data.storychap")
support.forget(*MODULES)
with mock.patch("builtins.print"):
    sidestory = support.import_with(MODULES[0], {}, DATA)    # the side-story data
    storychap = support.import_with(MODULES[1], {}, DATA)    # the story chapter data
support.forget(*MODULES)


# A room of the tower as the game receives it, with its doors as `lock_list`.
def room(number, room_id, lock_list):
    return {"room_num": number, "room_id": room_id, "status": 0, "pack_custom_info": "", "pack_special_status": "", "random_room": False,
            "random_room_connect": [], "lock_list": lock_list, "maze_room": False, "maze_room_connect": [], "room_tp_open": False,
            "maze_room_status": 0, "maze_room_group_id": 0}


# The made-up floor as the game receives it, with the doors of each room as given.
def floor_of(lock_lists):
    return {"map_id": 3011, "status": 0, "floor_idx": 1, "preview_status": False,
            "room_tbl": [room(1, 301101, lock_lists[0]), room(2, 301102, lock_lists[1])]}


# The towers of a side-story stage and of a story chapter.
class TowerInfoTest(unittest.TestCase):
    # A side-story tower starts on the first floor at its start room, and its rooms carry no lock list.
    def test_side_story(self):
        self.assertEqual(sidestory.tower_info(31, 301, 777), {
            "tower_id": 301, "floor_list": [floor_of([[], []])], "start_floor_idx": 1, "cur_floor_idx": 1, "cur_room_num": 1,
            "cur_tp_dir": 0, "tower_uuid": 777, "node_id": 0})

    # A chapter tower starts at the node's floor and room, and every door of an ordinary room is open.
    def test_story_chapter(self):
        opened = lambda target: [{"target_room_num": target, "locak_state": storychap.ROOM_LOCK_STATE_UNLOCK}]
        self.assertEqual(storychap.tower_info(601, 778), {
            "tower_id": 302, "floor_list": [floor_of([opened(2), opened(1)])], "start_floor_idx": 1, "cur_floor_idx": 1,
            "cur_room_num": 1, "cur_tp_dir": 0, "tower_uuid": 778, "node_id": 601})


if __name__ == "__main__":
    unittest.main()
