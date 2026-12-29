# Tests of the bag store (gate/account_data/resources.py) on a stand-in profile table:  python -m unittest discover tests

import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gate"))


# Gives every test a profile table with five of item 5000 in place of the real account store.
class BagStoreTest(unittest.TestCase):
    # Swaps the table in; the patches are undone after each test so other tests see the real store.
    # The store is imported here and not at the top.
    # Importing it while the tests are collected gave it modules that the saved fields tests disagreed with.
    # Those failed when all tests ran together.
    def setUp(self):
        from account_data import resources
        self.resources = resources
        self.profiles = {"a": {"bag_items": {"5000": {"count": 5, "uuid": 1}}}}
        for name, stand_in in (("_load_profiles", lambda: self.profiles), ("_save_profiles", lambda data: None),
                               ("_lock", threading.RLock())):
            patcher = mock.patch.object(resources, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    # A negative count is refused and takes nothing: it used to add that many items, and counts come from the client.
    def test_a_negative_count_is_refused(self):
        self.assertFalse(self.resources.consume_bag_item("a", 5000, -500))
        self.assertEqual(self.profiles["a"]["bag_items"]["5000"]["count"], 5)

    # Ordinary use still works: the exact amount, too much, and nothing at all.
    def test_ordinary_counts(self):
        self.assertTrue(self.resources.consume_bag_item("a", 5000, 2))
        self.assertFalse(self.resources.consume_bag_item("a", 5000, 4))
        self.assertTrue(self.resources.consume_bag_item("a", 5000, 0))
        self.assertEqual(self.profiles["a"]["bag_items"]["5000"]["count"], 3)

    # A picture frame picture given as an item becomes an owned picture, not a bag row; any other item still fills its bag row.
    def test_a_picture_is_never_a_bag_row(self):
        from features.wardrobe import data as wardrobe_data
        given = []
        with mock.patch.object(wardrobe_data, "ALL_PICTURES", {993001}), \
                mock.patch.object(self.resources, "add_extra_chartlet", lambda account, picture: given.append((account, picture))):
            self.assertEqual(self.resources.add_bag_item("a", 993001, 1), 1)
            self.assertEqual(self.resources.add_bag_item("a", 5000, 2), 7)
        self.assertEqual(given, [("a", 993001)])
        self.assertNotIn("993001", self.profiles["a"]["bag_items"])


if __name__ == "__main__":
    unittest.main()
