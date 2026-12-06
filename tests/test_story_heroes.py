# Tests of the chapter 3 sub-hero table (features/battle_team/story_heroes), with made-up floor presets.

import unittest
from unittest import mock

import support

# The made-up presets of stage 7: floor 1 bans nothing, floor 2 bans 1005 in place 3, floor 3 bans 1007 with no place.
TEAMS = {"7": [{"FloorIdx": 1}, {"FloorIdx": 2, "BanBuddy": [1005, 1006], "BanPos": [0, 0, 1]}, "text",
               {"FloorIdx": 3, "BanBuddy": [1007]}]}
# The made-up squad rules of chapter 1 (stage 10): floor 5 bans 1018 in place 3, floor 6 bans nothing, stage 11 (on floor 6) bans 1019 and keeps place 3 by standby.
CH1_RULES = {5: {"BanBuddy": [1018], "BanPos": [0, 0, 1]}, 6: {"BanBuddy": []}, 1011: {"BanBuddy": [1019], "StandbyId": [0, 0, 7]}}
# The made-up stages of chapter 1: stage 9 is on floor 5, stages 11 and 13 on floor 6.
CH1_STAGES = {9: {"floor_idx": 5}, 11: {"floor_idx": 6}, 13: {"floor_idx": 6}}
# What the real modules are replaced with.
STUBS = {"features.battle_team.data": support.stub("features.battle_team.data", CHAPTER_TEAMS=TEAMS),
         "features.fight_rooms.data": support.stub("features.fight_rooms.data", CHAPTER3_FILE={"point_id": 7}),
         "features.story_data.chapter1": support.stub("features.story_data.chapter1", EPISODE_ID=10, NODE_TO_FLOOR=CH1_STAGES),
         "features.story_data.storychap": support.stub("features.story_data.storychap", STAGE_RULE_BASE=1000,
                                                       floor_team_cfg=lambda point, rule: CH1_RULES.get(rule))}
STOOD_IN = list(STUBS)    # the replaced feature modules
support.forget("features.battle_team.story_heroes", *STOOD_IN)
with mock.patch("builtins.print"):
    story_heroes = support.import_with("features.battle_team.story_heroes", STUBS)    # the module under test
support.forget("features.battle_team.story_heroes", *STOOD_IN)


# The sub-hero table.
class StoryHeroesTest(unittest.TestCase):
    # A floor that bans a character gets it as the hero who joins, in the first banned place, or place 2 when none is banned.
    def test_sub_heroes(self):
        self.assertEqual(story_heroes.CHAPTER3_SUB_HEROES, {2: (3, 1005), 3: (2, 1007)})

    # A rule that bans a character keeps the banned place free for it, else the standby place; no ban, or no place, keeps nothing free.
    def test_sub_hero_slot(self):
        self.assertEqual(story_heroes.sub_hero_slot({"BanBuddy": [5, 6], "BanPos": [0, 1, 1]}), (2, 5))
        self.assertEqual(story_heroes.sub_hero_slot({"BanBuddy": [5], "BanPos": [], "StandbyId": [0, 0, 9]}), (3, 5))
        # the lineup closes seats 2 and 3, the standby hero of seat 3 is the one the join event brings in
        self.assertEqual(story_heroes.sub_hero_slot({"BanBuddy": [5], "BanPos": [None, True, True], "StandbyId": [None, None, 9]}), (3, 5))
        self.assertIsNone(story_heroes.sub_hero_slot({"BanBuddy": [5], "BanPos": [0], "StandbyId": [0]}))
        self.assertIsNone(story_heroes.sub_hero_slot({"BanBuddy": []}))
        self.assertIsNone(story_heroes.sub_hero_slot(None))

    # Chapter 1: floor 5 brings Enki in place 3; floor 6 has no rule of its own that does, but stage 11's rule on it brings Ninsar in place 3.
    # Another stage of the game, or a floor without a rule, brings nobody.
    def test_chapter1_sub_hero(self):
        self.assertEqual(story_heroes.chapter1_sub_hero(10, 5), (3, 1018, 10, 5))
        self.assertEqual(story_heroes.chapter1_sub_hero(10, 6), (3, 1019, 10, 6))
        self.assertIsNone(story_heroes.chapter1_sub_hero(10, 1))
        self.assertIsNone(story_heroes.chapter1_sub_hero(11, 5))
        self.assertIsNone(story_heroes.chapter1_sub_hero(None, 5))
        self.assertIsNone(story_heroes.chapter1_sub_hero(10, None))


if __name__ == "__main__":
    unittest.main()
