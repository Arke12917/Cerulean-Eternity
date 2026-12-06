# Tests of the shop (features/shop), with made-up products and gifts.

import unittest
from unittest import mock

import support
from core.router import Request, Router

# One top-up product: price 6, item 5 x60, a first-time bonus of 60 and no later one.
# One card of 30 days, at most 60 in total. A first offer unlocked by spending 6, with rewards for 2 days.
PRODUCTS = {
    "money": {"1": {"keys": ["m1"], "price": 6, "item": [5, 60], "first": 60, "extra": 0, "first_item": 5, "extra_item": 5}},
    "card": {"1": {"keys": ["c1"], "price": 30, "duration": 30, "limit": 60, "expire_mail": 2, "buy_award": [[5, 300]],
                   "daily_award": [3, 100], "drop": [{"item": 3, "min": 5, "max": 5, "weight": 1}]}},
    "first": {"cumulative_money": 6, "days": {"1": [[21, 2]], "2": [[22, 1]]}},
}
# Gifts: 10 costs currency, limit 1 for good; 11 is daily; 12 needs Seer level 5; 13 gives puzzle pieces and counts money.
GIFTS = {"gifts": {
    "10": {"items": [[1500, 1]], "cost": [3, 100]}, "11": {"items": [[1500, 1]], "reset_type": "daily", "buy_limit": 1},
    "12": {"items": [[1500, 1]], "seer_level": 5}, "13": {"items": [[980001, 2], [1500, 1]], "price": 6},
}}
# The two data files the rules read.
FILES = {"recharge_products.json": PRODUCTS, "gift_shop_awards.json": GIFTS}
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: FILES[path.replace("\\", "/").split("/")[-1]])    # the files
STORE = support.ProfileStore()    # stands in for the saved accounts; each test adds the functions it needs
MAIL = support.stub("features.mail.rules", send_template=lambda account, template, now: {"uuid": 1, "template": template})    # mail
# The real rules and gate side, each given the stand-ins it imports.
rules = support.import_with("features.shop.rules", {"gamedata": GAMEDATA})
with mock.patch("features.mail.rules", MAIL, create=True):
    shop_gate = support.import_with("features.shop.gate", {"state_store": STORE, "features.mail.rules": MAIL})    # tested with the rules


# The purchase, card, offer and gift rules.
class RulesTest(unittest.TestCase):
    # Store ids of every platform name products; unknown ids name none.
    def test_products(self):
        self.assertEqual((rules.find_product("m1"), rules.find_product("c1")), (("money", 1), ("card", 1)))
        self.assertIsNone(rules.find_product(None))

    # The first purchase gives the bonus; the offer unlocks at the threshold on that day.
    def test_buying_money(self):
        state = {}
        self.assertEqual(rules.buy_money(state, 1, 100, "m1"), [(5, 60), (5, 60)])
        self.assertEqual(rules.buy_money(state, 1, 101), [(5, 60)])
        self.assertEqual((state["first_day"], state["money"], state["history"]), (100, 12.0, {"m1": 1}))
        self.assertFalse(rules.money_list(state)[0]["bFirst"])

    # First offer days open one per day and are claimed together.
    def test_first_offer(self):
        state = {"first_day": 100}
        self.assertIsNone(rules.claim_first_offer({}, 100))
        self.assertEqual(rules.claim_first_offer(dict(state), 100), [(21, 2)])
        self.assertEqual(rules.claim_first_offer(state, 200), [(21, 2), (22, 1)])
        self.assertIsNone(rules.claim_first_offer(state, 201))
        self.assertEqual(rules.first_offer_info(state, 201)["get_award_day"], [1, 2])

    # Cards add days up to their limit, are claimed once a day, and are mailed once when they run out.
    def test_cards(self):
        state = {}
        self.assertEqual(rules.buy_card(state, 1, 100), [(5, 300)])
        self.assertIsNotNone(rules.buy_card(state, 1, 100))
        self.assertIsNone(rules.buy_card(state, 1, 100))
        self.assertEqual(rules.card_days_left(state, 1, 101), 59)
        self.assertEqual(rules.claim_card_day(state, 1, 101), ([(3, 100)], [(3, 5)]))
        self.assertIsNone(rules.claim_card_day(state, 1, 101))
        self.assertEqual(rules.expired_unmailed_cards(state, 159), [])
        self.assertEqual(rules.expired_unmailed_cards(state, 160), [(1, 160)])
        state["cards"]["1"]["expiry_mailed"] = 160
        self.assertEqual(rules.expired_unmailed_cards(state, 170), [])
        self.assertIsNone(rules.claim_card_day(state, 1, 170))

    # Daily gifts reset with the day; weekly and monthly use the shared periods; old records count once.
    def test_gift_windows(self):
        periods = lambda number, time: number * 1000 + time // 100
        self.assertEqual(rules.gift_window("weekly", 250, periods), 2002)
        self.assertEqual(rules.gift_window("monthly", 250, periods), 3002)
        self.assertEqual(rules.gift_window(None, 250, periods), rules.LIFETIME_WINDOW)
        daily = {"reset_type": "daily"}
        self.assertEqual(rules.bought_in_window({"count": 3, "window_key": 0, "window_count": 2}, daily, 20_000, periods), 2)
        self.assertEqual(rules.bought_in_window({"count": 3, "window_key": 5, "window_count": 2}, daily, 20_000, periods), 0)
        self.assertEqual(rules.bought_in_window({"count": 3, "window_key": None, "last_buy_time": 20_000}, daily, 20_000, periods), 1)
        self.assertEqual(rules.bought_in_window({"count": 3}, {}, 20_000, periods), 3)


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

    # The recorded details of one kind.
    def of(self, kind):
        return [detail for name, detail in self.events if name == kind]


# The messages, with stand-in connection, storage and services.
class ShopTest(unittest.TestCase):
    # A fresh account with 150 of currency 3, Seer level 1 and no outfits.
    def setUp(self):
        self.saved, self.res, self.buys, self.player, self.router = {}, {3: 150}, {}, Player(), Router()
        STORE.get_recharge_state = lambda account: self.saved
        STORE.save_recharge_state = lambda account, state: self.saved.update(state)
        STORE.get_res_amounts = lambda account: self.res
        STORE.add_res_amount = lambda account, item, count: self.res.__setitem__(item, self.res.get(item, 0) + count)
        STORE.get_gift_shop_buy_state = lambda account, gift: dict(self.buys.get(gift, {"count": 0, "last_buy_time": 0}))
        STORE.record_gift_shop_buy = lambda account, gift, now, window: self.buys.__setitem__(
            gift, {"count": 1, "last_buy_time": now, "window_key": window, "window_count": 1}) or 1
        self.granted, self.puzzles = [], []
        services = shop_gate.ShopServices(
            lambda items, **options: self.granted.extend(items), self.puzzles.extend, lambda: self.player.push("resources", None),
            lambda item: self.player.push("resource", item), lambda: 1, lambda items: False, lambda number, time: 0)
        self.shop = shop_gate.Shop(self.player, services)
        self.shop.register(self.router)

    # Sends one request and returns its answer.
    def ask(self, name, **body):
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.of("reply")[-1]

    # A purchase gives its items; unknown products and a full card are refused.
    def test_purchases(self):
        self.assertEqual(self.ask("c2gs_simulate_recharge", product_id="m1"), {"errcode": 0})
        self.assertEqual(self.ask("c2gs_simulate_recharge", product_id="x"), {"errcode": shop_gate.REFUSED})
        self.ask("c2gs_simulate_recharge", product_id="c1")
        self.ask("c2gs_simulate_recharge", product_id="c1")
        self.assertEqual(self.ask("c2gs_simulate_recharge", product_id="c1"), {"errcode": shop_gate.REFUSED})
        self.assertEqual(self.player.events[-1][0], "reply")

    # Card claims answer with the items; the offer claim works once; its daily gift is always refused.
    def test_claims(self):
        self.assertEqual(self.ask("c2gs_sign_monthly_card", type=1), {"errcode": shop_gate.REFUSED})
        self.ask("c2gs_simulate_recharge", product_id="c1")
        answer = self.ask("c2gs_sign_monthly_card", type=1)
        self.assertEqual((answer["errcode"], answer["fixed_award"]), (0, [{"id": 3, "count": 100, "uuid": 0}]))
        self.assertEqual(self.ask("c2gs_get_first_recharge_award"), {"errcode": 0})
        self.assertEqual(self.ask("c2gs_get_first_recharge_award"), {"errcode": shop_gate.REFUSED})
        self.assertEqual(self.ask("c2gs_get_first_recharge_day_award"), {"errcode": shop_gate.REFUSED})

    # Costs are taken once, limits and levels refuse, and puzzle pieces go their own way.
    def test_gifts(self):
        self.assertEqual(self.ask("c2gs_gift_shop_buy", gift_id=10), {"errcode": 0})
        self.assertEqual(self.res[3], 50)
        for gift_id in (10, 12, 99):
            self.assertEqual(self.ask("c2gs_gift_shop_buy", gift_id=gift_id), {"errcode": shop_gate.REFUSED}, gift_id)
        self.assertEqual(self.ask("c2gs_gift_shop_buy", gift_id=11), {"errcode": 0})
        self.assertEqual(self.ask("c2gs_gift_shop_buy", gift_id=13), {"errcode": 0})
        self.assertEqual(self.puzzles, [980001, 980001])
        self.assertEqual(self.saved["money"], 6.0)

    # A failing step answers "refused", and login screens that fail are only logged.
    def test_failures(self):
        STORE.get_recharge_state = mock.Mock(side_effect=RuntimeError("broken"))
        self.assertEqual(self.ask("c2gs_sign_monthly_card", type=1), {"errcode": shop_gate.REFUSED})
        self.assertEqual(self.ask("c2gs_get_first_recharge_award"), {"errcode": shop_gate.REFUSED})
        self.shop.push_recharge_state()
        self.assertEqual(self.shop.mail_expired_cards(), [])
        STORE.get_gift_shop_buy_state = mock.Mock(side_effect=RuntimeError("broken"))
        self.assertEqual(self.ask("c2gs_gift_shop_buy", gift_id=10), {"errcode": shop_gate.REFUSED})
        self.shop.push_gift_list()
        self.assertFalse([name for name, _ in self.player.events if name.startswith("gs2c_")])

    # An expired card gets one mail, returned for the caller to announce.
    def test_expiry_mail(self):
        self.saved.update(cards={"1": {"remaining": 1, "day": 0}})
        self.assertEqual([mail["template"] for mail in self.shop.mail_expired_cards()], [2])
        self.assertEqual(self.shop.mail_expired_cards(), [])


if __name__ == "__main__":
    unittest.main()
