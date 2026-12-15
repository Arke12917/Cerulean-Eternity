# Tests how tools/gamedata/verify.py reports the differences between two data files.

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "gamedata"))
import verify  # noqa: E402

# A file with ten skills; the other copy changes the material of the first five.
BUILT = {"skills": {str(skill): {"1": [2, {"1089": 3}]} for skill in range(1, 11)}}
OTHER = {"skills": {str(skill): {"1": [2, {("1080" if skill <= 5 else "1089"): 3}]} for skill in range(1, 11)}}


class VerifyTest(unittest.TestCase):
    # Only the first differences are listed, but the line says how many there are in all and in how many entries.
    def test_tally_counts_every_difference(self):
        every = verify.differences(BUILT, OTHER, limit=sys.maxsize)
        self.assertEqual(len(verify.differences(BUILT, OTHER)), verify.SHOWN)
        self.assertEqual(len(every), 10)    # a missing and an extra key for each of the five skills
        self.assertEqual(verify.tally(every), "  [10 differences in all, in 5 entries]")

    # A file with no more differences than are listed has nothing to add.
    def test_tally_is_empty_when_all_are_listed(self):
        self.assertEqual(verify.tally(verify.differences(BUILT, BUILT, limit=sys.maxsize)), "")
        few = verify.differences({"a": 1, "b": 2}, {"a": 1, "b": 3}, limit=sys.maxsize)
        self.assertEqual(verify.tally(few), "")


if __name__ == "__main__":
    unittest.main()
