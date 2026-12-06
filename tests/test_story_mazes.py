# Tests of the maze tables (features/story_mazes), with made-up table files.

import unittest

import support

# The made-up table files: room 2 of floor 10 punishes picks in room 1; library room 5 moves on when done.
TABLES = {"maze_punishment_room": {(10, 1): 2},
          "maze_scene": {(10, 3): {"loop": [1, 2], "on_done": None},
                         (10, 5): {"loop": [1, 2], "on_done": ("room", 6, 2)},
                         (10, 7): {"loop": [3], "on_done": "finish"}}}
STUBS = {"gamedata": support.stub("gamedata", table=lambda name: TABLES.get(name, {}))}    # no game files
support.forget("features.story_mazes.data")
data = support.import_with("features.story_mazes.data", STUBS)    # the module under test
support.forget("features.story_mazes.data")


# The maze tables.
class MazeTablesTest(unittest.TestCase):
    # Punishment rooms are looked up backwards, and the replayed rooms are among the fresh entry rooms.
    def test_derived(self):
        self.assertEqual(data.PICK_ROOM_OF_PUNISHMENT, {(10, 2): (10, 1)})
        self.assertEqual(data.FRESH_ENTRY_ROOMS - data.REPLAYED_ROOMS, {(102301, 2)})

    # Library doors loop into the slot, except a finished room's way on; unknown rooms have no doors.
    def test_slot_doors(self):
        data.SLOT_ROOMS = {10: 1}
        loop = [{"src_dir": door, "target_dir": door, "target_room_num": 1} for door in (1, 2)]
        self.assertEqual(data.slot_doors(10, 3), loop)
        self.assertEqual(data.slot_doors(10, 5), [loop[0], {"src_dir": 2, "target_dir": 1, "target_room_num": 6}])
        self.assertEqual(len(data.slot_doors(10, 7)), 1)
        self.assertEqual(data.slot_doors(10, 9), [])


if __name__ == "__main__":
    unittest.main()
