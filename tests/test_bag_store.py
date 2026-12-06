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


if __name__ == "__main__":
    unittest.main()
