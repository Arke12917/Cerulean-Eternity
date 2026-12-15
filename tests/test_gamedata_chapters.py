# Tests the chapter unlock rows of tools/gamedata/builders/chapters.py, with small made-up client tables.

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "gamedata", "builders"))
import chapters  # noqa: E402

# The client's condition table: a stage cleared, a Seer level, and a story stage finished.
CONDITIONS = {1: {"Type": 1024, "Param": {1: 500}, "Value": 1}, 2: {"Type": 1008, "Param": {}, "Value": 26}, 3: {"Type": 1083, "Param": {1: 77}, "Value": 1}}
# The client's chapter table: the first chapter has no condition (0), the second two, the third is a side story page, the fourth a hard chapter,
# the fifth is hidden, and the sixth is the pre-opened copy of another chapter.
CHAPTERS = {10: {"ChapterPage": 1, "ChapterMode": 1, "Condition": {1: 0, 2: 0}},
            20: {"ChapterPage": 1, "ChapterMode": 1, "Condition": {1: 1, 2: 2}},
            30: {"ChapterPage": 2, "ChapterMode": 1, "Condition": {1: 3}},
            40: {"ChapterPage": 1, "ChapterMode": 3, "Condition": {1: 1}},
            50: {"ChapterPage": 1, "ChapterMode": 1, "ShowOff": 1, "Condition": {1: 1}},
            60: {"ChapterPage": 1, "ChapterMode": 1, "OriginalChapter": 20, "Condition": {1: 1}}}


class UnlockRowsTest(unittest.TestCase):
    # Only the chapters the client counts as main line are written, each with its non-zero conditions.
    def test_main_line_chapters_only(self):
        rows = chapters.unlock_rows(CHAPTERS, CONDITIONS)
        self.assertEqual(list(rows), ["10", "20"])
        self.assertEqual(rows["10"], [])
        self.assertEqual(rows["20"], [{"type": 1024, "param": 500, "value": 1}, {"type": 1008, "param": 0, "value": 26}])


if __name__ == "__main__":
    unittest.main()
