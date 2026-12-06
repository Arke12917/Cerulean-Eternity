# Tests of where a floor stands in a chapter's order, and of the message that moves the hero (core/floors).

import unittest

import support  # noqa: F401 - sets the import paths
from core import floors


# The tests of the place of a floor.
class FloorIndexTest(unittest.TestCase):
    # A floor's place in the chapter order counts from 1, and a floor that is not in it is 1.
    def test_floor_index(self):
        order = [100, 101]
        self.assertEqual([floors.floor_index(order, floor) for floor in (100, 101, 5, None)], [1, 2, 1, 1])


# The tests of the message that moves the hero.
class TpRoomBodyTest(unittest.TestCase):
    # The message carries the tower, the room left and the door's direction.
    def test_body(self):
        self.assertEqual(floors.tp_room_body(7, 2, 3, 1), {"tower_id": 7, "floor_idx": 2, "room_num": 3, "src_tp_dir": 1})


if __name__ == "__main__":
    unittest.main()
