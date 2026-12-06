# Tests of the fight squad builder (features/battle_team), with made-up tables and saved data.

import os
import unittest
from unittest import mock

import support

# The made-up data files, by name. Character 1 has two buttons for skill 5 and skill effects 30 and 31.
# Stage 7 has two floors of preset squads and stage 8 names its floors; character 2 has a preset on each.
FILES = {"default_skill_list.json": {"1": [6, 5, 5], "2": [7], "1001001": [9]},
         "battle_skill_list.json": {"1": [3, 3]},
         "buddy_skill.json": {"1": {"Skill": [30, 31]}, "2": {}},
         "chapter_team.json": {"7": [{"BuddyRobot": {"2": 100}}, {"BuddyRobot": {"2": 200}}, "not a floor"],
                               "8": {"1": {"BuddyRobot": {"2": 100}}, "3": {"BuddyRobot": {"2": 200}}}},
         "fixed_buddy.json": {"100": {"Lv": 10},
                              "200": {"Lv": 20, "EquipId": 5, "WeaponFashionId": 9, "Gemstone": [1], "FashionId": 4,
                                      "PuzzleId": [11, 0, 12], "PuzzleQuality": [3], "AttrList": [[1]],
                                      "OutSkillLv": 6}}}


# Stands in for state_store: character 1 has levels and a weapon.
class State:
    pick, weapon = {}, 4    # the picked support character, and the equipped weapon

    # Saved levels.
    def get_buddy_progress(self, account, character):
        return {"lv": 40, "break_lv": 3, "advance": 2, "talent_lv": 1}

    # The equipped weapon.
    def get_equipped_instance_id(self, account, character):
        return self.weapon

    # Weapon 4 is saved; others are not.
    def get_instance(self, account, instance):
        return {"weapon_id": 77, "lv": 5, "break_lv": 1, "advance": 0} if instance == 4 else None

    # The profile, with the support pick.
    def load_profile(self, account):
        return {"assist_pick": self.pick}

    # Ancient Marks: only account "marked" has any.
    def get_puzzles(self, account):
        return account


STATE = State()    # the saved account
OUTFITS = mock.Mock()        # stands in for features/wardrobe/outfits.py
SKIN = mock.Mock()           # stands in for the wardrobe rules
LIMITS = mock.Mock()         # stands in for the borrowed-character limits
# Stands in for the Ancient Mark boards.
MARKS = support.stub("features.ancient_marks.board", build_graph=lambda character, puzzles: {
    "puzzle_place_infos": [character] if puzzles == "marked" else []})
# Two made-up characters with their default outfits.
ROSTER = support.stub("features.roster.data", CHARACTERS=[{"id": 1, "fashion_id": 301}, {"id": 2, "fashion_id": 302}])
# What the real modules are replaced with.
STUBS = {"gamedata": support.stub("gamedata", DATA_DIR=os.path.join("server", "data"),
                                  read_json=lambda path: FILES[os.path.basename(path)]),
         "state_store": STATE, "features.wardrobe.outfits": OUTFITS, "features.seer_level.seer": support.stub("seer", level_in_profile=lambda profile: 9),
         "features.roster.potential_toggle": support.stub("potential_toggle", run_limits=lambda account: "limits",
                                          effective_advance=lambda a, c, advance, p=None: advance + (p == "limits")),
         "features.roster.skill_levels": support.stub("skill_levels", level=lambda a, c, effect, advance: effect + advance),
         "features.ancient_marks.board": MARKS, "features.roster.data": ROSTER,
         "features.assist.limits": LIMITS, "features.wardrobe.rules": SKIN,
         "features.brute_force.data": support.stub("features.brute_force.data", STAGES={99: {}})}
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.battle_team.data", "features.battle_team.heroes"]
STOOD_IN = [name for name in STUBS if name.startswith("features.")]    # the replaced feature modules
support.forget(*MODULES, *STOOD_IN)
heroes = support.import_with("features.battle_team.heroes", STUBS)    # the builder, with the tables
data = heroes.data    # the tables it reads
support.forget(*MODULES, *STOOD_IN)


# The squad builder.
class SquadTest(unittest.TestCase):
    # A worn outfit 555, no weapon outfit and nothing picked.
    def setUp(self):
        OUTFITS.worn_by_account.side_effect, OUTFITS.worn_by_account.return_value = None, 555
        SKIN.worn_weapon_skin.side_effect, SKIN.worn_weapon_skin.return_value = None, 0
        STATE.pick, STATE.weapon = {}, 4

    # Builds a squad of (character, type) members for a stage and returns its heroes.
    def build(self, members, account="a", **stage):
        team = {"main_pos": 1, "buddys": [{"buddy_id": character, "buddy_type": kind, "pos": place}
                                          for place, (character, kind) in enumerate(members, start=1)]}
        return heroes.squad_body(fight_team=team, account_id=account, hero_uuid=42, **stage)["hero_list"]

    # Tables drop repeated button skills.
    def test_tables(self):
        self.assertEqual((data.BUTTON_SKILLS[1], data.BATTLE_SKILLS[1], data.SKILL_EFFECTS[2]), ([5, 6], [3], []))

    # An own hero has its saved levels, outfit, weapon and skill levels; other places are numbered from 2000.
    def test_own(self):
        SKIN.worn_weapon_skin.return_value = 8
        first, second = self.build([(1, 1), (2, 1)], account="marked")
        self.assertEqual((first["uuid"], first["type"], second["uuid"]), (42, 0, 2002))
        hero = first["data"]
        self.assertEqual((hero["lv"], hero["talent_lv"], hero["fashion"], hero["equip_fashion"]), (40, 2, 555, 8))
        self.assertEqual(hero["equip_data"], {"id": 77, "lv": 5, "break_lv": 1, "advance_lv": 0})
        self.assertEqual(hero["puzzle_graph"], {"puzzle_place_infos": [1]})
        self.assertEqual(hero["skill_data"], [{"id": 5, "lv": 1}, {"id": 6, "lv": 1}, {"id": 30, "lv": 32},
                                              {"id": 31, "lv": 33}])

    # Without an account everything is level 1 with default outfits and no skill effects.
    def test_no_account(self):
        hero = self.build([(1, 1)], account="")[0]["data"]
        self.assertEqual((hero["lv"], hero["fashion"], len(hero["skill_data"])), (1, 301, 2))
        self.assertNotIn("equip_data", hero)

    # An unreadable outfit falls back to the default and no weapon outfit; a missing weapon record is left out.
    def test_failures(self):
        OUTFITS.worn_by_account.side_effect = SKIN.worn_weapon_skin.side_effect = KeyError("x")
        STATE.weapon = 5
        hero = self.build([(1, 1)])[0]["data"]
        self.assertEqual(hero["fashion"], 301)
        self.assertNotIn("equip_fashion", hero)
        self.assertNotIn("equip_data", hero)

    # A trial hero gets the floor's preset, with its weapon, marks and skill level.
    def test_trial(self):
        hero = self.build([(2, 2)], point_id=7, story_floor_num=2)[0]
        self.assertEqual((hero["type"], hero["data"]["lv"], hero["data"]["fashion"], hero["data"]["equip_fashion"]),
                         (1, 20, 4, 9))
        self.assertEqual(hero["data"]["equip_data"], {"id": 5, "lv": 1, "break_lv": 1, "advance": 1,
                                                      "advance_lv": 1, "gemstone_list": [1]})
        self.assertEqual(hero["data"]["puzzle_graph"]["puzzle_place_infos"],
                         [{"id": 11, "quality": 3, "attr_list": [1]}, {"id": 12, "quality": 0, "attr_list": []}])
        self.assertEqual(hero["data"]["skill_data"], [{"id": 7, "lv": 6}])
        self.assertNotIn("_out_skill_lv", hero["data"])

    # The floor asked for comes first, by number or name, then the tutorial floor; others are searched after.
    def test_floors(self):
        for stage, floor, tutorial, level in ((7, None, 2, 20), (7, None, 1, 10), (7, None, None, 10),
                                              (8, 3, 1, 20), (8, None, 3, 10)):
            stats = heroes.trial_stats(2, point_id=stage, story_point_id=None, story_floor_num=floor,
                                       buddy_teach_floor_idx=tutorial)
            self.assertEqual(stats["lv"], level, (stage, floor, tutorial))
        for character, stage in ((1, 7), (2, 12), (2, None)):
            self.assertIsNone(heroes.trial_stats(character, point_id=stage, story_point_id=None,
                                                 story_floor_num=1, buddy_teach_floor_idx=1))

    # A trial member without a preset keeps the player's own levels but counts as a trial hero.
    def test_trial_without_preset(self):
        hero = self.build([(1, 2)], point_id=12)[0]
        self.assertEqual((hero["type"], hero["data"]["lv"]), (1, 40))

    # An endless run uses the potential switches it started with.
    def test_endless(self):
        self.assertEqual(self.build([(1, 1)], point_id=99)[0]["data"]["advance_lv"], 3)

    # A picked support character gets the owner's build and skins; an unpicked place stays empty.
    def test_support(self):
        lines = []
        self.assertEqual(heroes.squad_body(fight_team={"buddys": [{"buddy_id": 2, "buddy_type": 3}]}, account_id="a",
                                           hero_uuid=1, log=lines.append)["hero_list"][0]["data"]["id"], 1001001)
        self.assertIn("never picked", lines[0])
        STATE.pick = {"owner": "marked", "buddy_id": 2}
        LIMITS.owner_build.return_value = {"lv": 3, "break_lv": 1, "advance": 4, "talent_lv": 2,
                                           "equip": {"id": 8, "lv": 2, "break_lv": 0, "advance": 1}}
        SKIN.worn_weapon_skin.return_value = 6
        hero = self.build([(2, 3)])[0]
        self.assertEqual((hero["type"], hero["data"]["advance_lv"], hero["data"]["equip_data"]["id"],
                          hero["data"]["equip_fashion"], hero["data"]["skill_data"]),
                         (0, 4, 8, 6, [{"id": 7, "lv": 1}]))
        self.assertEqual(LIMITS.owner_build.call_args.args, ("marked", 2, 9))

    # Without a squad, or with only empty places, the single starting hero fights.
    def test_starter(self):
        lines = []
        for team in (None, {"buddys": []}, {"main_pos": 3, "buddys": [{"buddy_id": 0}]}):
            body = heroes.squad_body(fight_team=team, account_id="a", hero_uuid=None, log=lines.append)
            self.assertEqual((body["main_pos"], body["hero_list"][0]["uuid"], body["hero_list"][0]["data"]["id"],
                              body["hero_list"][0]["data"]["fashion"]), (1, 1, 1001001, 3001001))
        self.assertIn("starter hero", lines[-1])

    # Missing tables are empty, with a warning.
    def test_missing_tables(self):
        with mock.patch.object(data.gamedata, "read_json", side_effect=OSError("gone")), \
                mock.patch("builtins.print") as printed:
            self.assertEqual((data._by_character("a.json", list, "x"), data._presets()), ({}, ({}, {})))
        self.assertEqual(printed.call_count, 2)


if __name__ == "__main__":
    unittest.main()
