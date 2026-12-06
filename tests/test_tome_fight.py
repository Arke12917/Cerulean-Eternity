# Tests of the fight server's Tome of Fate tables, offers and run snapshot, with made-up tables.

import os
import unittest
from unittest import mock

import support

# The made-up data files, by name.
FILES = {
    "curse_effect.json": {"effects": [{"Id": "1", "Group": 2}]},
    "curse_group.json": {"group": {"Group": [1]}},
    "curse_event_data.json": {"events": {"5": {}}, "options": {"6": {}},
                              "groups": {"1": {"Ifshow": 1, "EventId": [5, 7]}, "2": {"Ifshow": 0, "EventId": [9]}}},
    "curse_option_effect.json": {"option_effect": {"1": {}}, "battle_buff": {"2": {}}},
    "curse_ability_upgrade.json": {"ability_upgrade": {"3": []}},
    "curse_ornament_data.json": {"ornaments": {"10": {}}, "main_buffs": {"11": {}}},
    "curse_ornament_pool.json": {"ornament_pool": {"12": [[1, 2], 3]}},
    "curse_card_ornament.json": {"card_ornament": {"13": "14"}},
    "curse_recuperation_data.json": {"recuperation": {"1": {}},
                                     "groups": {"4": [{"Recuperation": [0, 7, 8]}, {}]}},
    "curse_new_shop.json": {"shop": {"1": {"RefreshCost": 5, "slots": {"2": {}}}}, "slot": {"3": {"BlessId": ""}}},
    "curse_task_card.json": {"task_card": {"1": {}}, "task_card_group": {"2": [21, 22, 23]}},
    "curse_task_conditions.json": {"conditions": {
        "1": {"type": 100002, "param": [], "value": "3"}, "2": {"type": 100006, "param": [0, 77], "value": 1},
        "3": {"type": 100010, "param": [], "value": 1}, "4": {"type": 100011, "param": [9], "value": 1},
        "5": {"type": 100012, "param": [1], "value": 1}, "6": {"type": 100012, "param": [2], "value": 1},
        "7": {"type": 100013, "param": [], "value": 1}, "8": {"type": 100014, "param": [], "value": 1},
        "9": {"type": 5, "param": [], "value": 2}}},
    "curse_task_reward_buffs.json": {"buffs": {"1": {}}},
    # a pool of two schools: 1 weighs 10 and 2 weighs 5; blue (1) weighs 2 and gold (2) 0
    "curse_ability_data.json": {"ability_drop": {"50": {"SectWeigh": [[1, 10], [2, 5]],
                                                        "QualityWeigh": [[1, 2], [2, 0]], "ChooseCnt": 2},
                                                 "51": {"SectWeigh": [[1, 1]], "QualityWeigh": [[1, 1]]}},
                                "ability": {"101": {"Sect": 1, "Quality": 1, "MaxGrade": 3},
                                            "102": {"Sect": 2, "Quality": 1, "MaxGrade": 1},
                                            "103": {"Sect": 1, "Quality": 2},
                                            "104": {"Sect": 1, "Quality": 1}}},
}


# Stands in for gamedata.read_json.
def read_json(path):
    return FILES[os.path.basename(path)]


# What the real modules are replaced with.
STUBS = {"gamedata": support.stub("gamedata", DATA_DIR="data", read_json=read_json,
                                  table=lambda name: ["_curse_ring_debuffs"])}
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.tome_of_fate." + name for name in ("fight_data", "offers", "snapshot")]
support.forget(*MODULES)
offers = support.import_with("features.tome_of_fate.offers", STUBS)        # imports the tables
snapshot = support.import_with("features.tome_of_fate.snapshot", STUBS)    # the snapshot format
data = offers.data    # the tables the offers read
support.forget(*MODULES)


# The tables.
class TablesTest(unittest.TestCase):
    # Keys become numbers, only shown event groups are drawn from, and shop rules default to 0.
    def test_loading(self):
        self.assertEqual((data.DEBUFFS, data.EVENT_POOL, data.ORNAMENT_POOLS), ({1: {"Id": "1", "Group": 2}},
                                                                               [5, 7], {12: [1, 2]}))
        self.assertEqual(data.CARD_ORNAMENTS, {13: 14})
        self.assertEqual(data.SHOPS[1], {"RefreshCnt": 0, "RefreshCost": 5, "RefreshItem": 0, "slots": {2: {}}})
        self.assertEqual(data.SHOP_SLOT_BLESSINGS, {3: 0})

    # A failed load gives the fallback and says what stops working.
    def test_failure(self):
        with mock.patch.object(data.gamedata, "read_json", side_effect=OSError("gone")), \
                mock.patch("builtins.print") as printed:
            self.assertEqual(data._load(("a.json",), lambda rows: rows, "fallback", "x will not work"), "fallback")
        self.assertIn("x will not work", printed.call_args.args[0])


# The offers.
class OffersTest(unittest.TestCase):
    # All three wordings of a Lost Value change are read.
    def test_lost_value(self):
        self.assertEqual([offers.lost_value_change(text) for text in
                          ("Reduce Lost Value by 2", "Increase lost value by 3", "Gain 4 Lost Value",
                           "Lost Value -5", "Lost Value +6", "Nothing", None)], [-2, 3, 4, -5, 6, None, None])

    # Weighted picks skip entries with no weight and are the same every time.
    def test_weighted(self):
        entries = [["a", 0], ["b", 1], ["c", 0]]
        self.assertEqual(offers.weighted_pick(entries, 1, (3, 4)), ["b", 1])
        self.assertIsNone(offers.weighted_pick([["a", 0]], 1, 1))
        spread = {offers.weighted_pick([["a", 1], ["b", 3]], 1, (seed, 0))[0] for seed in range(200)}
        self.assertEqual(spread, {"a", "b"})

    # Only phrases below their top grade can be upgraded, in id order.
    def test_upgradable(self):
        self.assertEqual(offers.upgradable_phrases({104: 9, 102: 1, 101: 2, 999: 1}), [101])

    # Rest steps leave out empty places.
    def test_rest(self):
        self.assertEqual([offers.rest_options(4, step) for step in (0, 1, 2, 3)], [[], [7, 8], [], []])
        self.assertEqual(offers.rest_options(99, 1), [])

    # Task offers are distinct, limited to the group and repeatable.
    def test_tasks(self):
        offer = offers.task_offer(2, 5, (1, 2))
        self.assertEqual((sorted(offer), offers.task_offer(2, 5, (1, 2))), ([21, 22, 23], offer))
        self.assertEqual((offers.task_offer(2, 0, 1), offers.task_offer(9, 2, 1)), ([], []))

    # Each condition type watches its counter; task 9 counts Light Dust spent.
    def test_goals(self):
        goals = [offers.task_goal({"Condition": [number]}) for number in range(1, 10)]
        self.assertEqual(goals, [("room_pass", 3), ("get_item:77", 1), ("monster_died", 1), ("open_card:9", 1),
                                 ("ornament_gain", 1), (None, 1), ("lost_value_deleted", 1),
                                 ("room_pass_no_damage", 1), (None, 2)])
        self.assertEqual(offers.task_goal({"Id": 9, "Condition": [1]}), ("spent_item:500001", 3))
        self.assertEqual((offers.task_goal({}), offers.task_goal({"Condition": [0]})), ((None, 0), (None, 0)))

    # Offers leave out owned and weightless phrases, and one is offered however far ornaments shrink the offer.
    def test_phrases(self):
        offer = offers.phrase_offer(50, (1, 1), set())
        self.assertEqual(len(offer), 2)
        self.assertTrue({row["id"] for row in offer} <= {101, 102, 104})
        self.assertEqual(offers.phrase_offer(50, (1, 1), {101, 102, 104}), [])
        self.assertEqual(len(offers.phrase_offer(50, (1, 1), set(), count_change=-9)), 1)
        self.assertEqual(offers.phrase_offer(99, 1, set()), [])

    # The starting school and ornament bonuses only add weight to schools already in the pool.
    def test_weights(self):
        pool = data.PHRASE_DROPS[50]
        self.assertEqual(offers._school_weights(pool, 2, 3, {1: 4, 9: 100}), {1: 14, 2: 15})
        self.assertEqual(offers._school_weights(pool, 9, 3, None), {1: 10, 2: 5})

    # A certain upgrade raises the grade by one, but never past the phrase's top grade.
    def test_grades(self):
        self.assertEqual(offers._offered_grade(101, 1, 0, [1.0], 1), 2)
        self.assertEqual(offers._offered_grade(102, 1, 0, [1.0], 1), 1)
        self.assertEqual(offers._offered_grade(101, 1, 1, [1.0], 1), 1)
        self.assertEqual(offers._offered_grade(101, 5, 0, 0.5, 1), 3)


# The run snapshot.
class SnapshotTest(unittest.TestCase):
    # Sets, tuples and number keys survive saving as JSON; other types are refused.
    def test_round_trip(self):
        value = {1: {2, 3}, "a": (4, [None, True, 1.5]), (5, 6): "b"}
        self.assertEqual(snapshot.decode(snapshot.encode(value)), value)
        self.assertEqual(snapshot.encode({1: (2,)}), {"__dict": [[1, {"__tuple": [2]}]]})
        self.assertEqual(snapshot.decode({"plain": 1}), {"plain": 1})
        with self.assertRaises(TypeError):
            snapshot.encode(object())
        self.assertEqual(snapshot.FIELDS, ["_curse_ring_debuffs"])


if __name__ == "__main__":
    unittest.main()
