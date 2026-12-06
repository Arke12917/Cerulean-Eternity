# Tests of the ancient mark store (gate/account_data/puzzles.py) on a stand-in profile table:  python -m unittest discover tests

import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gate"))
from account_data import puzzles  # noqa: E402


# Gives every test an empty profile table in place of the real account store.
class PuzzleStoreTest(unittest.TestCase):
    # Swaps the table in; the patches are undone after each test so other tests see the real store.
    def setUp(self):
        self.profiles = {}
        self.saves = 0    # how many times the table was saved
        for name, stand_in in (("_load_profiles", lambda: self.profiles), ("_save_profiles", self._count_save),
                               ("_lock", threading.RLock())):
            patcher = mock.patch.object(puzzles, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    # Counts a save, as the real one would write to disk.
    def _count_save(self, data):
        self.saves += 1

    # Every mark ever obtained is kept for the Archive, also after the mark is taken apart ("Not Obtained" bug).
    def test_a_mark_stays_obtained_after_it_is_deleted(self):
        created = puzzles.add_puzzles("a", [(980001, 3, [41]), (980002, 3, [42])])
        self.assertEqual(puzzles.get_puzzle_archive_ids("a"), [980001, 980002])
        puzzles.delete_puzzles("a", [created[0]["uuid"]])
        self.assertEqual(sorted(self.profiles["a"]["puzzles"]), [str(created[1]["uuid"])])
        self.assertEqual(puzzles.get_puzzle_archive_ids("a"), [980001, 980002])

    # An account that had marks before the list existed is complete as soon as it is asked, from the marks it holds.
    def test_marks_held_before_the_list_existed_count(self):
        self.profiles["a"] = {"puzzles": {"7": {"uuid": 7, "id": 980005}}}
        self.assertEqual(puzzles.get_puzzle_archive_ids("a"), [980005])
        puzzles.delete_puzzles("a", [7])
        self.assertEqual(puzzles.get_puzzle_archive_ids("a"), [980005])

    # An unknown account has none, and asking does not create it.
    def test_unknown_account(self):
        self.assertEqual(puzzles.get_puzzle_archive_ids("nobody"), [])
        self.assertEqual(self.profiles, {})


if __name__ == "__main__":
    unittest.main()
