# Tests of the bag (features/bag) and the exchanges (features/exchange), with made-up tables.

import contextlib
import io
import os
import time
import unittest
from unittest import mock

import support
from core.router import Request, Router

NOW = [1_000 * 86400 + 12 * 3600]    # the stand-in clock: noon, after the day's reset
# The made-up data files, by name.
TABLES = {
    "item_exchange.json": {"exchanges": {
        "1": {"material": [3], "num": [10, 20], "target_id": 4, "count": 80, "tries_limit": 3},    # buys stamina
        "2": {"material": [4], "num": [1], "target_id": 3, "count": 5, "tries_limit": 9},          # paid in stamina
        "3": {"material": [5000], "num": [2], "target_id": 6000, "count": 1, "tries_limit": 9}}},  # bag for bag
    "item_combine.json": {"9": {"Material": [3, 5000], "Num": [10, 1], "TargetId": 6000, "Count": 2},
                          "10": {"Material": [6000, 3], "Num": [3, 5], "TargetId": 6001, "Count": 1},    # needs three of what 9 makes
                          "11": {"Material": [6000, 3], "Num": [3, 1], "TargetId": 6001, "Count": 1}},   # 10 at Workshop level 2
    "item_combine_links.json": {"aliases": {"6000": [9]}, "replacements": {"10": {"2": 11}}},
    "item_use.json": {    # crate 7000 lets the player pick one award per crate (at most 3 at a time); crate 7001 gives its whole group
        "crates": {"7000": {"mode": "select", "group": 1, "max_use": 3}, "7001": {"mode": "all", "group": 2, "max_use": 0}},
        "awards": {"1": {"item": 6000, "num": 2}, "2": {"item": 3, "num": 50}, "3": {"item": 4, "num": 7}},
        "groups": {"1": [1, 2], "2": [2, 3]}},
    "favor_system.json": {"levels": [{"exp_to_next": 10}, {"exp_to_next": 0}, {"exp_to_next": 50}],
                          "item_favor_value": {"3001": 4}, "favorite_gift": {"3001": {"buddy_id": 7, "repeat_favor": 12}}},
}
SHOP_ROWS = [    # shop 1001: one goods of each kind
    {"id": 1, "item": 22, "cost_id": 24, "cost_count": 5, "quota": 3, "reset_type": 1},
    {"id": 2, "item": 500, "cost_id": 24, "cost_count": 1, "condition_buddy": 7},
    {"id": 3, "item": 980010, "cost_id": 24, "cost_count": 1, "item_cnt": 2},
    {"id": 4, "item": 9000001, "cost_id": 24, "cost_count": 1},
    {"id": 5, "item": 6000, "cost_id": 24, "cost_count": 1, "reset_type": 3},
]


# One made-up data file; every other shop is empty.
def read(path):
    name = os.path.basename(path)
    if name == "exchange_shop_1001_goods.json":
        return {"entries": SHOP_ROWS}
    if name.startswith("exchange_shop_"):
        return {"entries": []}
    return TABLES[name]


# Stands in for state_store: currencies, bag, purchases, daily uses and affection.
class Store(support.ProfileStore):
    # A new account with some of everything.
    def reset(self):
        self.res = {3: 100, 24: 20}    # currencies
        self.bag = {5000: 5, 3001: 10, 7000: 4, 7001: 2}    # bag items; each bag entry's uuid is its item id
        self.bought = {}                  # (shop, goods) -> purchases
        self.uses = {}                    # exchange -> saved daily uses
        self.favor = {"favor_lv": 1, "favor_exp": 0, "favor_item_already_exp": 0, "gained_favor_award_level": 1}
        self.outfits, self.resets = [], []
        self.levels = {}                  # building type -> level

    # The building levels.
    def get_building_levels(self, account):
        return dict(self.levels)

    # Currency amounts.
    def get_res_amounts(self, account):
        return dict(self.res)

    # Changes a currency.
    def add_res_amount(self, account, item, count):
        self.res[item] = self.res.get(item, 0) + count

    # Bag entries.
    def get_bag_items(self, account):
        return {item: {"count": count} for item, count in self.bag.items()}

    # Adds to the bag.
    def add_bag_item(self, account, item, count):
        self.bag[item] = self.bag.get(item, 0) + count

    # Takes from the bag if there is enough.
    def consume_bag_item(self, account, item, count):
        if self.bag.get(item, 0) < count:
            return False
        self.bag[item] -= count
        return True

    # The item of a bag entry.
    def get_bag_item_id_by_uuid(self, account, uuid):
        return uuid if uuid in self.bag else None

    # Purchases of one goods.
    def get_exchange_buy_count(self, account, shop, goods):
        return self.bought.get((shop, goods), 0)

    # Counts a purchase.
    def increment_exchange_buy_count(self, account, shop, goods, count):
        self.bought[(shop, goods)] = self.bought.get((shop, goods), 0) + count
        return self.bought[(shop, goods)]

    # Resets passed periods.
    def apply_exchange_resets(self, account, shop, periods):
        self.resets.append((shop, periods))
        return []

    # An exchange's saved uses.
    def get_exchange_state(self, account, exchange):
        return self.uses.get(exchange, {"day_index": 0, "used_today": 0})

    # Records uses.
    def record_exchange_use(self, account, exchange, day, times):
        saved = self.get_exchange_state(account, exchange)
        used = saved["used_today"] if saved["day_index"] == day else 0
        self.uses[exchange] = {"day_index": day, "used_today": used + times}

    # Owns an outfit.
    def add_owned_fashion(self, account, outfit):
        self.outfits.append(outfit)

    # The account owns character 8 only.
    def is_buddy_owned(self, account, character):
        return character == 8

    # A character's affection.
    def get_buddy_favor(self, account, character):
        return dict(self.favor)

    # Saves affection.
    def set_buddy_favor(self, account, character, level, exp, item_exp, claimed):
        self.favor.update(favor_lv=level, favor_exp=exp, favor_item_already_exp=item_exp)


STORE = Store()    # the saved account
STORE.reset()
# Days and weeks from the battle pass calendar, simplified.
BATTLE_PASS = support.stub("features.battle_pass.rules", day_index=lambda now: now // 86400,
                           week_index=lambda now: now // (7 * 86400))
ACHIEVEMENTS = support.stub("features.achievements.rules", bump=mock.Mock())    # counts combines
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub_gamedata(read), "state_store": STORE,
    "clock": support.stub("clock", time=lambda: NOW[0], gmtime=time.gmtime),
    "features.wardrobe.outfits": support.stub("outfits", is_outfit=lambda item: item == 9000001),
    "features.battle_pass.rules": BATTLE_PASS, "features.achievements.rules": ACHIEVEMENTS}
MODULES = ["features." + name for name in ("exchange.rules", "exchange.gate", "bag.rules", "bag.gate")]    # rebuilt
support.forget("features.battle_pass.rules", "features.achievements.rules", *MODULES)
exchange_gate = support.import_with("features.exchange.gate", STUBS)    # imports the exchange rules
bag_gate = support.import_with("features.bag.gate", STUBS)    # imports the bag rules
exchange, bag = exchange_gate.rules, bag_gate.rules    # the rules the gates use
support.forget("features.battle_pass.rules", "features.achievements.rules", *MODULES)    # others must not find these


# Exchange rules.
class ExchangeRulesTest(unittest.TestCase):
    # A new account.
    def setUp(self):
        STORE.reset()

    # Quota periods count days, weeks or months by the daily reset.
    def test_periods(self):
        self.assertEqual([exchange.period_key(kind, 10 * 86400) for kind in (1, 2, 0)], [10, 1, 0])
        march = time.gmtime(1_000 * 86400)
        self.assertEqual(exchange.period_key(3, 1_000 * 86400 + 6 * 3600), march.tm_year * 12 + march.tm_mon)
        self.assertEqual(exchange.period_key(3), exchange.period_key(3, NOW[0]))
        self.assertEqual(exchange.apply_resets("", 1001), [])
        exchange.apply_resets("a", 1001)
        self.assertEqual(sorted(STORE.resets[-1][1]), [1, 5])
        self.assertEqual(exchange.apply_resets("a", 1002), [])

    # Each use of the day costs the next price; uses left reset daily.
    def test_prices_and_uses(self):
        self.assertEqual(exchange.price(exchange.EXCHANGES[1], 3, 3), 50)
        self.assertEqual(exchange.price(exchange.EXCHANGES[1], 1, 1), 20)
        self.assertEqual(exchange.remaining("a", 1), 3)
        exchange.record_use("a", 1, 2)
        self.assertEqual(exchange.remaining("a", 1), 1)
        NOW[0] += 86400
        self.assertEqual((exchange.remaining("a", 1), exchange.remaining("a", 99), exchange.remaining("", 1)), (3, 0, 0))

    # Stamina is free to pay and adds nothing; other items are paid from currencies or the bag.
    def test_paying(self):
        self.assertEqual(exchange.owned_amount("a", 4), float("inf"))
        self.assertEqual((exchange.owned_amount("a", 3), exchange.owned_amount("a", 5000)), (100, 5))
        for item, count in ((4, 10), (3, 10), (5000, 2)):
            exchange.pay("a", item, count)
            exchange.receive("a", item, 1)
        self.assertEqual((STORE.res[3], STORE.bag[5000], STORE.res.get(4)), (91, 4, None))

    # Quotas and required characters refuse purchases.
    def test_goods_refusals(self):
        self.assertIsNone(exchange.goods_refusal("a", 1001, 1, SHOP_ROWS[0], 3))
        self.assertIn("quota", exchange.goods_refusal("a", 1001, 1, SHOP_ROWS[0], 4))
        self.assertIn("buddy 7", exchange.goods_refusal("a", 1001, 2, SHOP_ROWS[1], 1))


# Bag rules.
class BagRulesTest(unittest.TestCase):
    # A new account.
    def setUp(self):
        STORE.reset()

    # Combining needs every material; currencies and bag items are both used.
    def test_combining(self):
        self.assertEqual(bag.shortfall("a", {9: 6}), (5000, 6, 5))
        self.assertIsNone(bag.shortfall("a", {9: 2}))
        self.assertEqual(bag.use_materials("a", {9: 2}), ([(6000, 4)], [3, 5000]))
        self.assertEqual((STORE.res[3], STORE.bag[5000]), (80, 3))

    # A material the account lacks is crafted from the tier below, lower tier first; the left over of it is kept.
    def test_combine_chain(self):
        self.assertEqual(bag.plan_crafts("a", 10, 1), {9: 2, 10: 1})    # three of 6000 are missing; one craft makes two
        self.assertEqual(bag.plan_crafts("a", 9, 1), {9: 1})            # nothing is missing
        STORE.bag[6000] = 2
        self.assertEqual(bag.plan_crafts("a", 10, 1), {9: 1, 10: 1})
        STORE.bag[6000] = 3
        self.assertEqual(bag.plan_crafts("a", 10, 1), {10: 1})
        STORE.bag[6000] = 0
        self.assertEqual(bag.use_materials("a", {9: 2, 10: 1}), ([(6000, 1), (6001, 1)], [3, 5000]))
        self.assertEqual((STORE.res[3], STORE.bag[5000]), (75, 3))
        self.assertEqual(bag.shortfall("a", {9: 1, 10: 1}), (6000, 3, 2))    # one craft of 9 is too few

    # The Workshop's level swaps a recipe for its cheaper one, and a missing table plans nothing.
    def test_combine_workshop_level(self):
        self.assertEqual(bag.plan_crafts("a", 10, 1), {9: 2, 10: 1})
        STORE.levels = {bag.COMBINE_BUILDING: 2}
        self.assertEqual(bag.combine_level("a"), 2)
        self.assertEqual(bag.plan_crafts("a", 10, 1), {9: 2, 11: 1})
        self.assertEqual(bag.recipe_at_level(10, 1), 10)

    # Gifts go to the last entry's character; unknown entries are skipped; favourites count more.
    def test_gifts(self):
        entries = [{"uuid": 3001, "count": 1, "param": 5}, {"uuid": 3001, "count": 1, "param": 7},
                   {"uuid": 5000, "count": 2}, {"uuid": 1}]
        self.assertEqual(bag.split_items("a", entries), ({3001: 2}, 7, {5000: 2}, []))
        self.assertEqual((bag.gift_experience({3001: 2}, 7), bag.gift_experience({3001: 2}, 5)), (24, 8))
        self.assertEqual(bag.add_affection(1, 0, 15), (2, 5))
        self.assertEqual(bag.add_affection(2, 0, 15), (2, 15))
        self.assertEqual(bag.add_affection(1, 0, 15 + 99), (2, 104))
        with mock.patch.object(bag, "AFFECTION_LEVELS", [{"exp_to_next": 1}, {"exp_to_next": 1}]):
            self.assertEqual(bag.add_affection(1, 0, 9), (2, 0))
        self.assertEqual(bag.give_gifts("a", 7, {3001: 1}), (12, 1, 2, 2))
        self.assertIsNone(bag.give_gifts("a", 7, {3001: 99}))
        # When a later kind is short, the earlier ones are not used up either (they were, for nothing).
        before = dict(STORE.bag)
        self.assertIsNone(bag.give_gifts("a", 7, {3001: 1, 5000: 99}))
        self.assertEqual(STORE.bag, before)
        self.assertIsNone(bag.give_gifts("a", 7, {3001: -5}))    # a negative count is refused
        self.assertEqual(STORE.bag, before)
        held = dict(STORE.bag)
        self.assertEqual(bag.use_up("a", {5000: -500}), (5000, -500, 5))    # a negative count is short, not a gain
        self.assertEqual(STORE.bag, held)
        self.assertIsNone(bag.use_up("a", {5000: 1}))
        self.assertEqual(bag.use_up("a", {5000: 9}), (5000, 9, 4))

    # Missing tables leave the bag and exchanges empty with warnings.
    def test_unreadable(self):
        broken = support.stub_gamedata(mock.Mock(side_effect=OSError("missing")))
        support.forget("features.bag.rules", "features.exchange.rules")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            empty_bag = support.import_with("features.bag.rules", {**STUBS, "gamedata": broken})
            empty_exchange = support.import_with("features.exchange.rules", {**STUBS, "gamedata": broken})
        support.forget("features.bag.rules", "features.exchange.rules")
        self.assertEqual((empty_bag.RECIPES, empty_bag.GIFT_VALUES, empty_bag.AFFECTION_LEVELS), ({}, {}, []))
        self.assertEqual((empty_exchange.EXCHANGES, empty_exchange.SHOPS[1004]), ({}, {}))
        self.assertGreaterEqual(output.getvalue().count("WARNING"), 9)


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "a"              # any logged-in account
    client_channel = "global"     # the English game, the usual case

    # Starts with nothing recorded.
    def __init__(self):
        self.events = []    # what happened, as (kind, detail), kept in order because order matters

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a message sent to the game.
    def push(self, name, body):
        self.events.append((name, body))

    # Records an answer.
    def reply(self, request, body):
        self.events.append(("reply", body))

    # The recorded kinds, without log lines.
    def sent(self):
        return [kind for kind, _detail in self.events if kind != "log"]


# The messages.
class MessagesTest(unittest.TestCase):
    REWARD = "gs2c_award_exchange"    # the shop's reward window

    # A new account and a connection with both features, whose services are recorded.
    def setUp(self):
        STORE.reset()
        self.player, self.router, self.capped = Player(), Router(), [False]
        record = lambda what: lambda *args, **kwargs: self.player.push(what, args)
        self.exchange = exchange_gate.Exchange(self.player, exchange_gate.ExchangeServices(
            weapon_catalog={500: {}}, grant_items=record("grant"), grant_marks=record("marks"), push_bag=record("bag"),
            push_resources=record("resources"), push_resource=record("resource"), push_outfits=record("outfits"),
            over_key_cap=lambda row, times: self.capped[0]))
        self.exchange.register(self.router)
        bag_gate.Bag(self.player, bag_gate.BagServices(
            grant_items=record("grant"), push_items=record("items"), push_resource=record("resource"),
            push_character=record("character"), push_voices=record("voices"),
            count_combines=record("combines"))).register(self.router)

    # Sends one request and returns what was sent for it.
    def ask(self, name, body=None):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body if body is not None else {})))
        return self.player.sent()

    # The answer.
    def answer(self):
        return next(detail for kind, detail in self.player.events if kind == "reply")

    # Exchanges pay, receive and record; refusals say how many uses are left.
    def test_exchange(self):
        self.assertEqual(self.ask("c2gs_exchange_virtual_res", {"exchange_id": 1, "consume_times": 1}),
                         ["resources", "resource", "reply"])
        self.assertEqual(self.answer()["remaining_times"], 2)
        self.assertEqual(self.ask("c2gs_exchange_virtual_res", {"exchange_id": 2, "consume_times": 1}),
                         ["resources", "resource", "reply"])
        self.assertEqual(self.ask("c2gs_exchange_virtual_res", {"exchange_id": 3, "consume_times": 1}),
                         ["bag", "bag", "resource", "reply"])
        for body in ({"exchange_id": 1, "consume_times": 9}, {"exchange_id": 99}, {"exchange_id": 3, "consume_times": 5}):
            self.assertEqual(self.ask("c2gs_exchange_virtual_res", body), ["reply"])
            self.assertEqual(self.answer()["errcode"], exchange_gate.REFUSED, body)
        self.capped[0] = True
        self.ask("c2gs_exchange_virtual_res", {"exchange_id": 1, "consume_times": 1})
        self.assertEqual(self.answer(), {"errcode": exchange_gate.REFUSED, "remaining_times": 2})
        self.assertEqual(self.ask("c2gs_exchange_virtual_res", {"exchange_id": 1}), ["reply"])

    # A negative count to buy is refused and changes nothing; it paid the player and lowered the purchase count.
    def test_negative_purchase_is_refused(self):
        before = (dict(STORE.res), dict(STORE.bag))
        for count in (-100, 0.5, "3"):
            self.assertEqual(self.ask("c2gs_buy_exchange_goods", {"shop_id": 1001, "goods_id": 1, "buy_cnt": count}), ["reply"])
            self.assertEqual(self.answer()["errcode"], exchange_gate.REFUSED, count)
        self.assertEqual((STORE.res, STORE.bag), before)

    # Every kind of goods sends its own set of updates.
    def test_goods(self):
        sent = self.ask("c2gs_buy_exchange_goods", {"shop_id": 1001, "goods_id": 1, "buy_cnt": 1})
        self.assertEqual(sent, ["bag", "resources", "resource", "resource", self.REWARD, "reply"])
        STORE.res[24] = 20
        self.assertEqual(self.ask("c2gs_buy_exchange_goods", {"shop_id": 1001, "goods_id": 2}), ["reply"])
        self.assertEqual(self.answer()["errcode"], exchange_gate.REFUSED)    # needs character 7
        with mock.patch.dict(SHOP_ROWS[1], condition_buddy=0):
            sent = self.ask("c2gs_buy_exchange_goods", {"shop_id": 1001, "goods_id": 2})
        self.assertEqual(sent, ["grant", "bag", "resources", "resource", "resource", "reply"])
        sent = self.ask("c2gs_buy_exchange_goods", {"shop_id": 1001, "goods_id": 3})
        self.assertEqual(sent, ["marks", "resources", "resource", "gs2c_award_record", "reply"])
        sent = self.ask("c2gs_buy_exchange_goods", {"shop_id": 1001, "goods_id": 4})
        self.assertEqual(sent, ["resources", "resource", self.REWARD, "outfits", "reply"])
        self.assertEqual(STORE.outfits, [9000001])
        self.ask("c2gs_buy_exchange_goods", {"shop_id": 1001, "goods_id": 5})
        self.assertEqual(STORE.bag[6000], 1)
        STORE.res[24] = 0
        self.assertEqual(self.ask("c2gs_buy_exchange_goods", {"shop_id": 1001, "goods_id": 5}), ["reply"])
        for body in ({"shop_id": 9, "goods_id": 1}, {"shop_id": 1001, "goods_id": 99}):
            self.ask("c2gs_buy_exchange_goods", body)
            self.assertEqual(self.answer()["errcode"], 0)

    # A failure during a purchase is logged and still answered "success"; login pushes log their errors.
    def test_failures(self):
        with mock.patch.object(STORE, "get_exchange_buy_count", side_effect=RuntimeError("broken")):
            self.assertEqual(self.ask("c2gs_buy_exchange_goods", {"shop_id": 1001, "goods_id": 1}), ["reply"])
        self.assertEqual(self.answer()["errcode"], 0)
        self.ask("c2gs_use_items")
        self.player.events.clear()
        self.exchange.push_shop_list()
        self.exchange.push_remaining()
        self.assertEqual(self.player.sent(), ["gs2c_exchange_shop_list", "gs2c_init_exchange_times"])
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.exchange.push_shop_list()
        self.exchange.push_remaining()
        self.exchange._push_shop_reward(1, 1)
        self.player.account_id = ""
        self.player.push = mock.Mock()
        self.exchange.push_remaining()
        self.player.push.assert_not_called()

    # Combining answers last; refusals only answer.
    def test_combine(self):
        self.assertEqual(self.ask("c2gs_combine_items", {"cid": 9}), ["grant", "items", "resource", "combines", "reply"])
        ACHIEVEMENTS.bump.assert_called_with("a", "merge", 1)
        sent = [event for event in self.player.events if event[0] in ("items", "resource")]
        self.assertEqual(sent, [("items", ([5000],)), ("resource", (3,))])    # the bag item by an update, the currency by its own push
        for body in ({"cid": 9, "num": 99}, {"cid": 5}, {"cid": 9, "num": -1}):
            self.assertEqual(self.ask("c2gs_combine_items", body), ["reply"])

    # A combine that needs a lower tier crafts it, uses it up, and sends every material it took; the left over is given.
    def test_combine_chain_request(self):
        self.assertEqual(self.ask("c2gs_combine_items", {"cid": 10}), ["grant", "items", "resource", "combines", "reply"])
        self.assertEqual((STORE.res[3], STORE.bag[5000]), (75, 3))
        granted = [event for event in self.player.events if event[0] == "grant"]
        self.assertEqual(granted, [("grant", ([(6000, 1), (6001, 1)],))])
        STORE.bag[5000] = 1    # only one craft of the lower tier is possible, two are needed
        self.assertEqual(self.ask("c2gs_combine_items", {"cid": 10, "num": 2}), ["reply"])
        self.assertEqual((STORE.res[3], STORE.bag[5000]), (75, 1))    # a refusal takes nothing

    # Using gifts and other items; a level-up unlocks voices; failures are only logged.
    def test_use(self):
        entry = lambda uuid, count, param=0: {"uuid": uuid, "count": count, "param": param}
        use = lambda *entries: self.ask("c2gs_use_items", {"consume_list": {"item_list": list(entries)}})
        self.assertEqual(use(entry(3001, 3, 7)), ["items", "character", "voices", "reply"])
        self.assertEqual(use(entry(3001, 1, 5)), ["items", "character", "reply"])
        self.assertEqual(use(entry(5000, 99), entry(3001, 1, 5)), ["items", "character", "reply"])
        self.assertEqual(self.answer()["errcode"], bag_gate.REFUSED)
        self.assertEqual(use(entry(5000, 1)), ["items", "reply"])
        self.assertEqual(next(detail for kind, detail in self.player.events if kind == "items")[0], [5000])
        self.assertEqual(use(entry(3001, 99, 5)), ["reply"])
        self.assertEqual(use(entry(3001, 1)), ["reply"])
        with mock.patch.object(STORE, "get_bag_item_id_by_uuid", side_effect=RuntimeError("broken")):
            self.assertEqual(use(entry(3001, 1, 5)), ["reply"])

    # Crates give what the player picked (select crates) or the whole group, use up the crates, and refuse anything wrong
    # without using up anything. Before this fix the crate was used up (or ignored) and gave nothing.
    def test_crates(self):
        entry = lambda uuid, count, param=0: {"uuid": uuid, "count": count, "param": param}
        use = lambda *entries: self.ask("c2gs_use_items", {"consume_list": {"item_list": list(entries)}})
        granted = lambda: next(detail for kind, detail in self.player.events if kind == "grant")[0]
        self.assertEqual(use(entry(7000, 2, 1), entry(7000, 1, 2)), ["grant", "items", "reply"])
        self.assertEqual(next(detail for kind, detail in self.player.events if kind == "items")[0], [7000])
        self.assertEqual(sorted(granted()), [(3, 50), (6000, 4)])
        self.assertEqual((STORE.bag[7000], self.answer()["errcode"]), (1, 0))
        self.assertEqual(use(entry(7001, 2)), ["grant", "items", "reply"])
        self.assertEqual(sorted(granted()), [(3, 100), (4, 14)])
        self.assertEqual(STORE.bag[7001], 0)
        STORE.bag[7000], STORE.bag[7001] = 4, 2
        for entries in ((entry(7000, 2, 3),), (entry(7000, 5, 1),), (entry(7000, 4, 1),), (entry(7000, 1, 0),), (entry(7001, 3),)):
            self.assertEqual(use(*entries), ["reply"], entries)    # 3 is not in the group; over what is held; over the limit
            self.assertEqual(self.answer()["errcode"], bag_gate.REFUSED, entries)
        self.assertEqual((STORE.bag[7000], STORE.bag[7001]), (4, 2))


if __name__ == "__main__":
    unittest.main()
