# Tests of reviving (features/revive), with made-up price lists and a stand-in fight.

import unittest
from unittest import mock

import support

PRICED, FREE, UNPRICED = 100, 200, 300    # stages revived for an item, for nothing, and not at all
# The made-up price file: list 1 costs item 2: 100, then 2000, then 3000 each time; list 2 is free.
PRICE_FILE = {"points": {str(PRICED): 1, str(FREE): 2},
              "reborn": {"1": {"cost_id": [2, 2, 2], "cost_num": [100, 2000, 3000]},
                         "2": {"cost_id": [0], "cost_num": [0]}}}


# Stands in for state_store: the item amounts.
class Store(support.ProfileStore):
    balance = None    # item -> amount held

    # The amounts.
    def get_res_amounts(self, account):
        return dict(self.balance)

    # Changes an amount.
    def add_res_amount(self, account, item, change):
        self.balance[item] = self.balance.get(item, 0) + change


STORE = Store()    # the saved amounts
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: PRICE_FILE)    # reads the price file
MODULES = ["features.revive." + name for name in ("data", "rules", "gate")]    # rebuilt around the stand-ins
support.forget(*MODULES)
revive_gate = support.import_with("features.revive.gate", {"gamedata": GAMEDATA, "state_store": STORE})    # tested
rules, data = revive_gate.rules, revive_gate.rules.data    # the ones the gate uses
support.forget(*MODULES)


# Stands in for the fight connection, which knows who has fallen and counts revives.
class Fight:
    current_point_id = PRICED    # the stage the fight is on

    # `fallen` are the fallen heroes.
    def __init__(self, fallen):
        self.fallen = list(fallen)    # heroes still down
        self.revived = []             # heroes revived, in order
        self._revive_cnt = 0          # revives so far
        self.combat = self            # the hero combat, which holds what a revive needs

    # The curse ring events, which this made-up fight answers itself.
    @property
    def curse_events(self):
        return self

    # Who has fallen.
    def downed_hero_uuids(self):
        return sorted(self.fallen)

    # Stands the heroes up.
    def note_heroes_revived(self, heroes):
        self.revived += heroes
        self.fallen = [hero for hero in self.fallen if hero not in heroes]
        self._revive_cnt += max(1, len(heroes))


# The price file and costs.
class RulesTest(unittest.TestCase):
    # Only stages with a price list can be revived on.
    def test_price_list(self):
        self.assertEqual(rules.price_list(PRICED)["cost_num"][0], 100)
        self.assertIsNone(rules.price_list(UNPRICED))
        self.assertIsNone(rules.price_list(None))

    # Each hero is one more revive; later ones cost the last price. No heroes still cost one revive.
    def test_cost(self):
        prices = rules.price_list(PRICED)
        self.assertEqual(rules.cost(prices, 0, 1), (2, 100))
        self.assertEqual(rules.cost(prices, 1, 2), (2, 5000))
        self.assertEqual(rules.cost(prices, 9, 1), (2, 3000))
        self.assertEqual(rules.cost(prices, 0, 0), (2, 100))

    # Without the file no stage can be revived on.
    def test_unreadable(self):
        broken = support.stub("gamedata", DATA_DIR="data", read_json=mock.Mock(side_effect=OSError("missing")))
        name = "features.revive.data"
        support.forget(name)
        with mock.patch("builtins.print") as printed:
            empty = support.import_with(name, {"gamedata": broken})
        support.forget(name)
        self.assertEqual((empty.STAGE_PRICES, empty.PRICES, printed.call_count), ({}, {}, 1))


# The connection side.
class ReviveTest(unittest.TestCase):
    # A rich account in a priced fight with two fallen heroes.
    def setUp(self):
        STORE.balance = {2: 10000}
        self.player = support.RecordingPlayer()
        self.fight = Fight([11, 12])
        self.stage, self.tower = PRICED, 0
        self.revive = revive_gate.Revive(self.player, revive_gate.ReviveServices(
            fight=lambda: self.fight, stage=lambda: self.stage, last_tower=lambda: self.tower,
            push_progress=lambda tower: self.player.push("progress", tower),
            push_currency=lambda item: self.player.push("currency", item)))

    # Sends one revive message and returns its answer code.
    def ask(self, name, body=None):
        request = mock.Mock(body=body)
        request.name = name
        self.player.events.clear()
        self.revive._on_revive(request)
        return self.player.first("reply")["errcode"]

    # Revives pay in order: one hero 100, then every fallen one, then the last price twice.
    def test_paid_revives(self):
        self.assertEqual(self.ask("c2gs_revive_single_hero", {"uuid": 11}), 0)
        self.assertEqual((STORE.balance[2], self.fight._revive_cnt), (9900, 1))
        self.assertEqual(self.ask("c2gs_revive_heros"), 0)
        self.assertEqual((STORE.balance[2], self.fight._revive_cnt), (7900, 2))
        self.fight.fallen = [21, 22]
        self.assertEqual(self.ask("c2gs_revive_heros"), 0)
        self.assertEqual((STORE.balance[2], self.fight._revive_cnt, self.fight.revived), (1900, 4, [11, 12, 21, 22]))

    # With too few items nothing changes.
    def test_not_enough(self):
        STORE.balance = {2: 10}
        self.assertEqual(self.ask("c2gs_revive_single_hero", {"uuid": 5}), 1)
        self.assertEqual((STORE.balance[2], self.fight._revive_cnt, self.player.sent()), (10, 0, ["reply"]))

    # Without an account, a fight or a price list it is refused. The fight's stage is used if the server has none.
    def test_refused(self):
        self.stage = UNPRICED
        self.assertEqual(self.ask("c2gs_revive_heros"), 1)
        self.stage = None
        self.assertEqual(self.ask("c2gs_revive_heros"), 0)
        fight, self.fight = self.fight, None
        self.assertEqual(self.ask("c2gs_revive_heros"), 1)
        self.fight = fight
        self.player.account_id = ""
        self.assertEqual(self.ask("c2gs_revive_heros"), 1)

    # Free revives take nothing; the tower's progress is re-sent, and an error doing so is only logged.
    def test_free_and_progress(self):
        self.stage, self.tower = FREE, 7
        self.assertEqual(self.ask("c2gs_revive_heros"), 0)
        self.assertEqual((STORE.balance[2], self.player.sent()), (10000, ["progress", "reply"]))
        self.revive._services = self.revive._services._replace(push_progress=mock.Mock(side_effect=KeyError("tower")))
        self.assertEqual(self.ask("c2gs_revive_heros"), 0)
        self.assertTrue(any("re-push failed" in line for line in self.player.lines()))

    # Both messages are the revive's.
    def test_register(self):
        router = mock.Mock()
        self.revive.register(router)
        self.assertEqual([call.args[0] for call in router.add.call_args_list],
                         ["c2gs_revive_single_hero", "c2gs_revive_heros"])


if __name__ == "__main__":
    unittest.main()
