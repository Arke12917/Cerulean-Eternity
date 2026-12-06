# Tests of the squad rule lookup of the story stages (features.story_data.storychap.floor_team_cfg), with made-up rule tables.

import importlib
import unittest
from unittest import mock

import support  # noqa: F401  (puts the repository folders on the import path)

storychap = importlib.import_module("features.story_data.storychap")
story_heroes = importlib.import_module("features.battle_team.story_heroes")

# The rule of floor 17 reserves seat 3 for a character that a scene event brings in; floor 16 reserves nothing.
FLOOR_16 = {"FloorIdx": 16, "BanBuddy": [], "BanPos": []}
FLOOR_17 = {"FloorIdx": 17, "BanBuddy": [1001024], "BanPos": [None, None, True]}


class FloorTeamRuleTest(unittest.TestCase):
    # A stage's rules kept as a list, which is how most stages are stored.
    def test_list_of_rules(self):
        with mock.patch.object(storychap, "_CHAPTER_TEAM", {"100": [FLOOR_16, FLOOR_17]}):
            self.assertIs(storychap.floor_team_cfg(100, 17), FLOOR_17)
            self.assertIsNone(storychap.floor_team_cfg(100, 18))

    # A stage whose table does not start at 1 is stored as a dict keyed by the floor number; its floors have rules all the same.
    def test_dict_of_rules(self):
        with mock.patch.object(storychap, "_CHAPTER_TEAM", {"100": {"16": FLOOR_16, "17": FLOOR_17}}):
            self.assertIs(storychap.floor_team_cfg(100, 17), FLOOR_17)
            self.assertEqual(story_heroes.sub_hero_slot(storychap.floor_team_cfg(100, 17)), (3, 1001024))
            self.assertIsNone(story_heroes.sub_hero_slot(storychap.floor_team_cfg(100, 16)))
            self.assertIsNone(storychap.floor_team_cfg(100, 18))

    # A stage with no rules at all.
    def test_unknown_stage(self):
        with mock.patch.object(storychap, "_CHAPTER_TEAM", {}):
            self.assertIsNone(storychap.floor_team_cfg(100, 17))


if __name__ == "__main__":
    unittest.main()
