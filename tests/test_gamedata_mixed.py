# Tests the small rules of tools/gamedata/builders/mixed.py that do not need the client's files.

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "gamedata", "builders"))
import mixed  # noqa: E402

PLACEHOLDER = [1, 1, 1, 1, 1, 1, 1]
REAL = [88.8, 97.6, 107.2, 117.7, 117.7, 129.3, 142.1]


class AdvanceCoeffTest(unittest.TestCase):
    # A character with only placeholders in the Global table takes the CN client's real row.
    def test_placeholder_row_takes_the_cn_row(self):
        rows = {"1001025": {"Coeff": PLACEHOLDER, "Id": 1001025}}
        filled = mixed.fill_placeholder_rows(rows, {"1001025": {"Coeff": REAL, "Id": 1001025}})
        self.assertEqual(filled["1001025"], {"Coeff": REAL, "Id": 1001025})

    # A real Global row stays whatever CN has, and a row that is a placeholder in CN too stays a placeholder.
    def test_other_rows_stay(self):
        rows = {"1001001": {"Coeff": [52.5] * 7, "Id": 1001001}, "1001028": {"Coeff": PLACEHOLDER, "Id": 1001028}}
        cn = {"1001001": {"Coeff": REAL, "Id": 1001001}, "1001028": {"Coeff": PLACEHOLDER, "Id": 1001028}, "1001099": {"Coeff": REAL, "Id": 1001099}}
        filled = mixed.fill_placeholder_rows(rows, cn)
        self.assertEqual(filled["1001001"]["Coeff"], [52.5] * 7)
        self.assertEqual(filled["1001028"]["Coeff"], PLACEHOLDER)
        self.assertNotIn("1001099", filled)    # a character only CN has is not added


if __name__ == "__main__":
    unittest.main()
