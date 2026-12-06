# Tests of Retrieval (features/retrieval), with small made-up draw tables.

import unittest
from unittest import mock

import support
from core.router import Request, Router

# Item cells: 10 is a five-star character, 11 a weapon, 12 a plain item.
BASE = {"10": [1001005, 1, 1], "11": [2001001, 1, 1], "12": [500, 3, 3]}
# Top layer 1: the character cell (guaranteed after 3 draws) or the weapon cell; layer 2 only the item cell.
LAYERS = {"1": [[10, 1, "char"], [11, 99, "weapon"]], "2": [[12, 1, "item"]]}
# Banner 1000 (group 5): one or three draws, key 21, five-sixths price for three. Banner 3 is a choose banner.
POOLS = {
    "1000": {"Group": 5, "Type": 2, "DropList": [{"id": 1}], "DrawCnt": [1, 3], "FreeCount": [1, 0], "CostId": 21,
             "CostCnt": 10, "Discount": 0.5, "Arg": [], "Guarantee": [7, 0]},
    "3": {"Group": 6, "Type": 4, "DropList": [{"id": 1}], "DrawCnt": [1], "FreeCount": None, "CostId": 22, "CostCnt": 1,
          "Discount": 1, "Arg": [1], "Guarantee": []},
}
# Every table the rules read.
TABLES = {"pools": POOLS, "layers": LAYERS, "base": BASE, "guarantee": {"1": [[1, 10, 7, 3]]},
          "guarantee_limit": {}, "groups": {"5": {"SaveType": 2, "Arg": [90, 2]}, "6": {"SaveType": 1, "Arg": [5]}},
          "choose": {"1": {"Group": 1, "BuddyId": 1001001, "DropList": [{"id": 2}]}}, "select_reward": {"1": {"BuddyId": [1001005], "Count": 2, "DrawPool": [1000]}},
          "free_draw": {}, "buddy_quality": {"1001005": 5}}
STORE = support.ProfileStore()    # stands in for the saved accounts; each test adds the functions it needs
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: TABLES)    # the draw tables
CLOCK = support.stub("clock", time=lambda: 1_800_000_000)    # a fixed moment
ACHIEVEMENTS = support.stub("features.achievements.rules", bump=lambda *args: None, note_first_draw=lambda *args: False)    # counts nothing
# The real rules and gate side, each given the stand-ins it imports.
rules = support.import_with("features.retrieval.rules", {"gamedata": GAMEDATA, "state_store": STORE, "clock": CLOCK})
rules.ACTIVE_POOLS = [1000, 3]
support.forget("features.achievements.rules", "features.retrieval.gate")    # so the stand-in above is the one imported
retrieval_gate = support.import_with("features.retrieval.gate",
                                     {"state_store": STORE, "clock": CLOCK, "features.achievements.rules": ACHIEVEMENTS})    # tested with the rules


# A random generator whose rolls are fixed: `roll` for weights, the low end for counts.
class FixedRandom:
    # `roll` is returned by random(): near 1 picks the last cell, 0 the first.
    def __init__(self, roll):
        self.roll = roll    # chosen by each test to pick the first or the last cell

    # The fixed roll.
    def random(self):
        return self.roll

    # The smallest count.
    def randint(self, low, high):
        return low


# The draw rules.
class RulesTest(unittest.TestCase):
    # Bad requests are refused with their reason.
    def test_refused_draws(self):
        state = {"groups": {}, "selected": []}
        self.assertEqual(rules.draw(state, 9, 1)[0], "pool not open")
        self.assertEqual(rules.draw(state, 1000, 3)[0], "bad cnt_index")
        self.assertEqual(rules.draw(state, 1000, 0)[0], "bad cnt_index")

    # The guarantee forces its cell on the third draw without it, and the free draw costs nothing.
    def test_guarantee_and_free_draw(self):
        state = {"groups": {}, "selected": []}
        refusal, rolled = rules.draw(state, 1000, 2, rng=FixedRandom(0.99), now=0)
        self.assertIsNone(refusal)
        self.assertEqual([item for item, _count in rolled["leaves"]], [2001001, 2001001, 1001005])
        self.assertEqual(rolled["forced"], [False, False, True])
        self.assertEqual(rolled["cost"], (21, 15))
        refusal, single = rules.draw(state, 1000, 1, rng=FixedRandom(0.0), now=0)
        self.assertEqual((single["cost"], single["free"]), ((21, 0), ("pool", 1)))

    # The draw is counted, the free draw used, and the history cut to the group's length.
    def test_finishing_a_draw(self):
        state = {"groups": {}, "selected": []}
        update = rules.finish(state, 1000, [{"id": 1, "cnt": 1}] * 3, now=5, free=("pool", 1))
        self.assertEqual((update["draw_pool"]["draw_cnt"], update["draw_pool"]["free_cnts"]), (3, [1, 0]))
        self.assertEqual(len(state["groups"]["5"]["records"]), 2)
        self.assertEqual(rules.total_draws(state), 3)

    # Soft pity rises after its start; duplicates pay forms, or more marks once maxed.
    def test_pity_and_duplicates(self):
        self.assertEqual(rules.soft_pity_multiplier(39, 70), 1)
        self.assertEqual(rules.soft_pity_multiplier(50, 70), 4)
        self.assertEqual(rules.duplicate_rewards(1001005, 0), (20005, 1, 10))
        self.assertEqual(rules.duplicate_rewards(1001005, rules.FORM_MAX_COUNT), (20005, 0, 15))
        boosted = rules._boosted([[1, 10, "a"], [2, 90, "b"]], 1, 3)
        self.assertEqual([weight for _cell, weight, _name in boosted], [30, 70])

    # Choosing a target changes the layer; the pick reward needs enough draws and works once.
    def test_choice_and_pick_reward(self):
        state = {"groups": {}, "selected": []}
        self.assertEqual(rules.set_choose(state, 1000, 1), "not a choose pool")
        self.assertEqual(rules.set_choose(state, 3, 9), "bad choose id")
        self.assertIsNone(rules.set_choose(state, 3, 1))
        self.assertEqual(rules.layer_for(3, state["groups"]["6"]["pools"]["3"]), 2)
        self.assertEqual(rules.select_reward_check(state, 1, 1001005), "not enough draws")
        rules.finish(state, 1000, [{"id": 1, "cnt": 1}] * 2, now=0)
        self.assertIsNone(rules.select_reward_check(state, 1, 1001005))
        state["selected"].append(1)
        self.assertEqual(rules.select_reward_check(state, 1, 1001005), "already claimed")


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "a"              # any logged-in account
    client_channel = "global"     # the English game, the usual case

    # Starts with nothing recorded.
    def __init__(self):
        self.events = []    # what happened, as (kind, detail), in order

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a message sent to the game.
    def push(self, name, body):
        self.events.append((name, body))

    # Records an answer.
    def reply(self, request, body):
        self.events.append(("reply", body))

    # The recorded details of one kind.
    def of(self, kind):
        return [detail for name, detail in self.events if name == kind]


# The messages, with stand-in storage and services.
class RetrievalTest(unittest.TestCase):
    # A new account holding 100 keys and no characters.
    def setUp(self):
        self.res, self.owned, self.forms, self.given = {21: 100}, set(), {}, []
        STORE.profiles.clear()
        STORE.get_retrieval = lambda account: STORE.profiles.get("draws", {"groups": {}, "selected": []})
        STORE.set_retrieval = lambda account, state: STORE.profiles.__setitem__("draws", state)
        STORE.get_res_amounts = lambda account: self.res
        STORE.add_res_amount = lambda account, item, count: self.res.__setitem__(item, self.res.get(item, 0) + count)
        STORE.list_instances = lambda account: {}
        STORE.add_instance = lambda account, item, wielder: self.given.append(("weapon", item))
        STORE.add_bag_item = lambda account, item, count: self.given.append(("bag", item, count))
        STORE.get_bag_items = lambda account: self.forms
        STORE.is_buddy_owned = lambda account, buddy: buddy in self.owned
        STORE.update_buddy_progress = lambda account, buddy: self.owned.add(buddy)
        STORE.unlock_buddy_with_starter_weapon = lambda account, buddy, weapon: self.owned.add(buddy)
        self.player, self.router, self.calls = Player(), Router(), []
        record = lambda name: lambda *args: self.calls.append(name)    # a service that only records that it was used
        names = retrieval_gate.RetrievalServices._fields[2:]
        services = retrieval_gate.RetrievalServices({2001001: {"buddy_id": 1, "quality": 3}}, {}, *[record(name) for name in names])
        self.retrieval = retrieval_gate.Retrieval(self.player, services)
        self.retrieval.register(self.router)

    # Sends one request and returns its answer.
    def ask(self, name, **body):
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.of("reply")[-1]

    # A three-draw gives weapons and a new character, charges the keys and updates the game before answering.
    def test_a_ten_draw(self):
        with mock.patch.object(rules, "random", FixedRandom(0.99)):
            answer = self.ask("c2gs_draw", draw_pool_id=1000, cnt_index=2)
        self.assertEqual(answer["errcode"], 0)
        self.assertEqual([result["new"] for result in answer["draw_result"]], [True, False, True])
        self.assertEqual(self.res[21], 85)
        self.assertEqual(self.res[23], 20)
        self.assertIn("push_characters", self.calls)
        self.assertIn("push_avatars", self.calls)    # the new character unlocks their avatar
        self.assertEqual(self.player.events[-2][0], "reply")

    # A second copy of a character becomes a form; without keys the draw is refused.
    def test_duplicates_and_missing_keys(self):
        self.owned.add(1001005)
        self.assertEqual(self.retrieval._give_character(1001005), (False, (20005, 1, 10)))
        self.assertEqual(self.retrieval._duplicate_entry((20005, 0, 15), 2), {"id": 24, "count": 15, "index": 2})
        self.res[21] = 0
        self.assertEqual(self.ask("c2gs_draw", draw_pool_id=1000, cnt_index=2), {"errcode": retrieval_gate.NOT_ENOUGH_KEYS})
        self.assertEqual(self.ask("c2gs_draw", draw_pool_id=5, cnt_index=1), {"errcode": retrieval_gate.REFUSED})

    # Drops that are neither characters nor weapons go to currency or the bag.
    def test_other_drops(self):
        self.retrieval._give_drops([(500, 3), (5000, 2)])
        self.assertEqual((self.res[500], self.given), (3, [("bag", 5000, 2)]))

    # The two hidden achievements count when their conditions are met.
    def test_draw_achievements(self):
        counted = []
        with mock.patch.object(retrieval_gate.achievements, "bump", lambda account, counter: counted.append(counter)), \
                mock.patch.object(retrieval_gate.achievements, "note_first_draw", lambda account, day: True):
            self.retrieval._count_achievements({"leaves": [(1001005, 1)], "forced": [False]}, [{"id": 1}] * 10)
        self.assertEqual(counted, ["ten_same", "first5"])

    # Choice and pick reward answer success or refusal, and the login messages are sent.
    def test_choice_pick_and_login(self):
        self.assertEqual(self.ask("c2gs_set_choose_pool_draw_id", draw_pool_id=3, draw_popl_choose_id=1), {"errcode": 0})
        self.assertEqual(self.ask("c2gs_select_draw_buddy", id=1, select_buddy_id=1001005), {"errcode": retrieval_gate.REFUSED})
        STORE.profiles["draws"] = {"groups": {"5": {"pools": {"1000": {"draw_cnt": 2, "free": [0, 0]}}, "counters": {}, "records": []}},
                                   "selected": []}
        self.assertEqual(self.ask("c2gs_select_draw_buddy", id=1, select_buddy_id=1001005), {"errcode": 0})
        self.assertIn(1001005, self.owned)
        self.retrieval.push_banners()
        self.assertEqual([name for name, _ in self.player.events if name.startswith("gs2c_")][-2:],
                         ["gs2c_draw_group_list", "gs2c_free_draw_data"])


if __name__ == "__main__":
    unittest.main()
