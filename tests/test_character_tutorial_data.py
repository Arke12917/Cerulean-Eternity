# Tests that the character tutorial tables agree with each other.

import ast
import os
import unittest

# The folder with the authored game data tables.
TABLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "gamedata", "authored", "data", "tables")


# Reads one authored table, a Python literal in a text file.
def table(name: str) -> dict:
    with open(os.path.join(TABLES, name + ".txt"), encoding="utf-8") as source:
        return ast.literal_eval(source.read())


class CharacterTutorialDataTest(unittest.TestCase):
    # Every tutorial with a fight is in the list the game is sent, since the game locks a tutorial it was not sent.
    def test_every_tutorial_is_listed(self):
        self.assertEqual(sorted(table("buddy_teach_points")), sorted(table("buddy_teach_cfg")))

    # The floor count of each tutorial is the number of floors its fight has.
    def test_floor_counts_match_the_fights(self):
        counts = table("buddy_teach_points")
        for tutorial, (_fight, floors, _direction, _character) in table("buddy_teach_cfg").items():
            self.assertEqual(counts[tutorial], len(floors), tutorial)


if __name__ == "__main__":
    unittest.main()
