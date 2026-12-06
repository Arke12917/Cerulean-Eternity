# Tests of the roster (features/roster), with made-up characters, weapons and saved data.

import unittest
from unittest import mock

import support

HERO, FRIEND = 1001, 1002        # two characters
BLADE = 2001                     # the first one's weapon
# The made-up table files: two offered characters (one hidden but backported), one hidden and one without skills.
CHARACTER_TABLE = {"buddies": [
    {"id": HERO, "weapon_id": BLADE, "fashion_id": 31, "skills": [11, 12]},
    {"id": 1003, "weapon_id": 0, "fashion_id": 33, "skills": [], "visible": True},
    {"id": 1004, "weapon_id": 0, "fashion_id": 34, "skills": [41], "visible": False},
    {"id": 1001025, "weapon_id": 0, "fashion_id": 35, "skills": [51], "visible": False, "all_fashions": [35, 36]}]}
# One blue weapon and one better one, both the first character's.
WEAPON_TABLE = {"weapons": {str(BLADE): {"buddy_id": HERO, "quality": 3}, "2002": {"buddy_id": HERO, "quality": 5}}}
# Story entries: one listed from the start, one at bond level 3 and one at 9.
STORY_TABLE = {"by_buddy": {str(HERO): [{"archive_id": 1, "event": "ADD"},
                                        {"archive_id": 2, "event": "BOND", "favor_lv": 3},
                                        {"archive_id": 3, "event": "BOND", "favor_lv": 9}]}}


# The made-up table at a path.
def read_table(path):
    if "weapon_data" in path:
        return WEAPON_TABLE
    return STORY_TABLE if "archives" in path else CHARACTER_TABLE


# Stands in for state_store: character progress, weapons, bond and read entries.
class Store(support.ProfileStore):
    # A new account owning the first character with a weapon.
    def reset(self):
        self.profiles = {}
        self.owned = [HERO]
        self.progress = {HERO: {"lv": 20, "break_lv": 4, "advance": 3, "talent_lv": 1, "exp": 7}}
        self.weapons = {9: {"weapon_id": BLADE, "buddy_id": HERO, "lv": 5, "break_lv": 2, "exp": 3, "locked": True,
                            "advance": 2}}
        self.equipped = {HERO: 9}

    # The owned characters.
    def list_owned_buddy_ids(self, account):
        return list(self.owned)

    # A character's levels.
    def get_buddy_progress(self, account, character):
        return dict(self.progress.get(character, {"lv": 1, "break_lv": 1, "advance": 1, "talent_lv": 0, "exp": 0}))

    # Every skill is at level 6.
    def get_skill_progress(self, account, character, skill):
        return {"lv": 6}

    # The equipped weapon's number.
    def get_equipped_instance_id(self, account, character):
        return self.equipped.get(character)

    # One weapon.
    def get_instance(self, account, uuid):
        return dict(self.weapons[uuid]) if uuid in self.weapons else None

    # Every weapon.
    def list_instances(self, account):
        return {uuid: dict(weapon) for uuid, weapon in self.weapons.items()}

    # Bond level 4.
    def get_buddy_favor(self, account, character):
        return {"favor_lv": 4, "favor_exp": 2, "favor_item_already_exp": 1, "gained_favor_award_level": 3}

    # The first story entry has been read.
    def get_buddy_archive_read_ids(self, account):
        return [1]

    # No Ancient Marks.
    def get_puzzles(self, account):
        return {}


STORE = Store()    # the saved account
STORE.reset()
# The power calculation, replaced by one that reports what it was given.
POWER = mock.Mock(return_value=500)
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub("gamedata", DATA_DIR="data", read_json=read_table),
    "features.roster.skill_levels": support.stub("skill_levels", load_max_levels=lambda: {11: 7},
                                 virtual_level_for_advance=lambda advance: advance),
    "features.roster.combat_power": support.stub("combat_power", calc_buddy_final_score=POWER),
    "features.roster.potential_toggle": support.stub("potential_toggle", effective_advance=lambda account, character, advance: advance),
    "state_store": STORE, "clock": support.stub("clock", time=lambda: 1000),
    "features.ancient_marks.board": support.stub(
        "features.ancient_marks.board", build_graph=lambda character, marks: {"puzzle_place_infos": []}),
    "features.assist.data": support.stub("features.assist.data", BORROWED_MEMBER=3, FRIEND_ROW=1),
    "features.wardrobe.rules": support.stub(
        "features.wardrobe.rules", worn_outfit=lambda account, catalog, character: 31 if character in catalog else 0)}
MODULES = ["features.roster." + name for name in ("data", "rules", "gate")]    # rebuilt around the stand-ins
PACKAGES = ["features.ancient_marks.board", "features.assist.data", "features.wardrobe.rules"]    # likewise replaced
support.forget(*MODULES, *PACKAGES)
roster_gate = support.import_with("features.roster.gate", STUBS)    # imports the rules and tables
rules, data = roster_gate.rules, roster_gate.data    # the ones the gate uses
support.forget(*MODULES, *PACKAGES)


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "a"    # any logged-in account

    # Starts with nothing recorded.
    def __init__(self):
        self.events = []    # what happened, as (kind, detail), kept in order because order matters

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a message sent to the game.
    def push(self, name, body):
        self.events.append((name, body))

    # The recorded kinds, without log lines.
    def sent(self):
        return [kind for kind, _detail in self.events if kind != "log"]


# The tables.
class DataTest(unittest.TestCase):
    # Hidden characters and ones without skills are left out; backported ones stay. Numbers count the offered ones.
    def test_characters(self):
        self.assertEqual([(row["id"], row["buddy_uuid"], row["weapon_uuid"]) for row in data.CHARACTERS],
                         [(HERO, 1, 1001), (1001025, 2, 1002)])
        self.assertEqual(data.CATALOG[1001025]["all_fashions"], [35, 36])
        self.assertEqual(data.CATALOG[HERO]["all_fashions"], [31])
        self.assertEqual(data.STARTER_WEAPONS, {HERO: BLADE})

    # Unreadable tables give nothing instead of stopping the server.
    def test_unreadable(self):
        broken = support.stub("gamedata", DATA_DIR="data", read_json=mock.Mock(side_effect=OSError("missing")))
        name = "features.roster.data"
        support.forget(name)
        with mock.patch("builtins.print") as printed:
            empty = support.import_with(name, dict(STUBS, gamedata=broken))
        support.forget(name)
        self.assertEqual((empty.CHARACTERS, empty.WEAPONS, empty.STORIES), ([], {}, {}))
        self.assertEqual(printed.call_count, 3)


# The cards.
class RulesTest(unittest.TestCase):
    # A new account.
    def setUp(self):
        STORE.reset()
        POWER.reset_mock(side_effect=True)
        self.lines = []

    # The talent level follows the breakthrough level, up to 5.
    def test_talent_level(self):
        for saved, broken, expected in ((1, 4, 3), (4, 2, 4), (0, 1, 0), (0, 9, 5)):
            self.assertEqual(rules.talent_level({"talent_lv": saved, "break_lv": broken}), expected)

    # The power calculation gets the equipped weapon's levels, or level 1 without one.
    def test_combat_score(self):
        self.assertEqual(rules.combat_score("a", data.CATALOG[HERO]), 500)
        self.assertEqual(POWER.call_args.args, (HERO, 20, 4, 3, [6, 6], BLADE, 2, 3, [], 5, 2))
        STORE.equipped = {}
        rules.combat_score("a", data.CATALOG[HERO])
        self.assertEqual(POWER.call_args.args[5:], (None, 1, 3, [], 1, 1))

    # No account, unknown characters and failed calculations give 0 power.
    def test_combat_power_of(self):
        self.assertEqual(rules.combat_power_of("", HERO, self.lines.append), 0)
        self.assertEqual(rules.combat_power_of("a", 5, self.lines.append), 0)
        self.assertEqual(rules.combat_power_of("a", HERO, self.lines.append), 500)
        POWER.side_effect = ValueError("bad")
        self.assertEqual(rules.combat_power_of("a", HERO, self.lines.append), 0)
        self.assertIn("bad", self.lines[-1])

    # A card has the capped skill levels, unlocked story entries and the equipped weapon.
    def test_character_card(self):
        card = rules.character_card("a", HERO, self.lines.append)
        self.assertEqual([(skill["lv"], skill["virtual_level"]) for skill in card["lSkill"]], [(7, 6), (6, 6)])
        self.assertEqual(card["lArchives"], [{"archive_id": 1, "state": 1}, {"archive_id": 2, "state": 0}])
        self.assertEqual((card["weapon"], card["power"], card["talent_lv"], card["fashion"]), (9, 500, 3, 31))
        self.assertIsNone(rules.character_card("a", 5, self.lines.append))
        POWER.side_effect = ValueError("bad")
        self.assertEqual(rules.character_card("a", HERO, self.lines.append)["power"], 0)
        self.assertIn("bad", self.lines[-1])

    # A weapon names its owner only while equipped, and keeps its own date.
    def test_weapon_card(self):
        card = rules.weapon_card("a", 9, STORE.weapons[9], 1000)
        self.assertEqual((card["owner"], card["lock"], card["create_time"]), (HERO, 1, 1000))
        STORE.equipped = {}
        spare = dict(STORE.weapons[9], locked=False, create_time=5)
        card = rules.weapon_card("a", 9, spare, 1000)
        self.assertEqual((card["owner"], card["lock"], card["create_time"]), (0, 0, 5))

    # A squad shows a borrowed member only when they are the friend's character picked.
    def test_battle_squad(self):
        lent = {"power": 900, "lv": 40, "break_lv": 5, "fashion": 32}
        lookups = rules.SquadLookups(support_row=lambda *args: lent if args[0] == "owner" else None,
                                     log=self.lines.append)
        team = {"main_pos": 2, "buddys": [{"pos": 1, "buddy_id": HERO},
                                          {"pos": 2, "buddy_id": FRIEND, "buddy_type": 3}]}
        self.assertEqual([member["pos"] for member in rules.battle_squad("a", team, lookups)], [1])
        STORE.profiles["a"] = {"assist_pick": {"owner": "owner", "buddy_id": FRIEND}}
        squad = rules.battle_squad("a", team, lookups)
        self.assertEqual(list(squad[1]), ["pos", "buddy_id", "power", "status", "is_main", "lv", "break_lv",
                                          "fashion"])
        self.assertEqual([(m["status"], m["is_main"], m["power"]) for m in squad], [(0, False, 500), (1, True, 900)])
        STORE.profiles["a"] = {"assist_pick": {"owner": "gone", "buddy_id": FRIEND}}
        shown = rules.battle_squad("a", team, lookups)
        self.assertEqual([(member["pos"], member["is_main"]) for member in shown], [(1, True)])

    # No squad, and a squad without an account, still work.
    def test_empty_squads(self):
        lookups = rules.SquadLookups(support_row=lambda *args: None, log=self.lines.append)
        self.assertEqual(rules.battle_squad("a", None, lookups), [])
        shown = rules.battle_squad("", {"buddys": [{"pos": 1, "buddy_id": 5}]}, lookups)
        self.assertEqual((shown[0]["power"], shown[0]["lv"], shown[0]["fashion"]), (0, 0, 0))


# The connection side.
class RosterTest(unittest.TestCase):
    # A new account and a roster whose services are recorded.
    def setUp(self):
        STORE.reset()
        POWER.reset_mock(side_effect=True)
        self.player = Player()
        self.roster = roster_gate.Roster(self.player, roster_gate.RosterServices(
            support_row=lambda *args: None, fight_team=lambda: {"buddys": [{"pos": 3, "buddy_id": HERO}]},
            sync_achievements=lambda: self.player.push("achievements", None)))

    # The lists and single cards are sent; achievements go before the character list.
    def test_screens(self):
        STORE.owned = [HERO, 5]
        self.roster.push_characters()
        self.assertEqual(self.player.sent(), ["achievements", "gs2c_buddy_list"])
        self.assertEqual(len(self.player.events[-2][1]["buddys"]), 1)
        self.player.events.clear()
        self.roster.push_weapons()
        self.roster.push_weapon(9)
        self.roster.push_weapon(8)
        self.roster.push_character(HERO)
        self.roster.push_character(5)
        self.assertEqual(self.player.sent(), ["gs2c_equip_list", "gs2c_equip_info", "gs2c_buddy_info"])

    # Single pushes send one card after an upgrade; without them the whole list is sent again.
    def test_updates(self):
        for single, expected in ((True, ["achievements", "gs2c_buddy_info", "gs2c_equip_info"]),
                                 (False, ["achievements", "gs2c_buddy_list", "gs2c_buddy_info", "gs2c_equip_list"])):
            self.player.events.clear()
            with mock.patch.object(data, "SINGLE_PUSH", single):
                self.roster.push_character_update(HERO)
                self.roster.push_weapon_update(9)
            self.assertEqual(self.player.sent(), expected)

    # Cards and squads: another account's card, and the current fight's squad by default.
    def test_cards(self):
        self.assertEqual(self.roster.card(HERO)["id"], HERO)
        self.assertEqual(self.roster.card_of("b", HERO)["id"], HERO)
        self.assertEqual(self.roster.combat_power(HERO), 500)
        self.assertEqual(self.roster.battle_squad()[0]["pos"], 3)
        self.assertEqual(self.roster.battle_squad({"buddys": []}), [])

    # Screens log errors instead of raising.
    def test_errors(self):
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.roster._services = self.roster._services._replace(sync_achievements=lambda: None)
        for push, args in ((self.roster.push_characters, ()), (self.roster.push_character, (HERO,)),
                           (self.roster.push_weapons, ()), (self.roster.push_weapon, (9,))):
            self.player.events.clear()
            push(*args)
            self.assertIn("failed", self.player.events[-1][1])


if __name__ == "__main__":
    unittest.main()
