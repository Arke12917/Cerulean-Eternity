# Tests of the battle pass (features/battle_pass), with a small made-up season.

import calendar
import copy
import unittest
from unittest import mock

import support
from core import awards, task_states
from core.router import Request, Router


# A task of `kind` needing `value`, rewarding `items`, about `param`.
def task(kind, value, items, param=0):
    return {"type": kind, "value": value, "items": items, "param": param}


# Three levels (level 2 has a choose-one reward) and one task of each kind of counting.
TABLE = {
    "season": {"id": 9, "grade_exp": 100, "circulate_exp": 200, "week_max_exp": 150, "buy_max_grade": 3, "cost_item": 3,
               "cost_count": 10, "circulate": [[2, 5]], "buy": {"1": [[3, 6]], "2": [[12, 500]], "3": [[3, 1]]},
               "levels": [{"lv": 1, "normal": [[1002, 1]], "senior": [[1003, 1]]},
                          {"lv": 2, "normal": [], "senior": [], "select": {"choices": [[600, 2010, 1]]},
                           "select_senior": {"choices": [[601, 2011, 1]]}},
                          {"lv": 3, "normal": [[1004, 1]], "senior": []}]},
    "tasks": {"1": task(1014, 1, [[8, 2], [12, 60]]), "2": task(1004, 2, [[1, 9]], 8), "3": task(1027, 40, [[12, 500]], 4),
              "4": task(1014, 2, [[9, 1]]), "5": task(1004, 1, [[5, 1]], 9), "6": task(1120, 5, [[12, 1]], 28),
              "7": task(1004, 1, [[5, 1]], 99), "8": task(1066, 3, [[6, 1]])},
    "daily": [1, 3], "daily_points": [2], "weekly": [4, 7], "weekly_points": [5], "season_tasks": [6],
    "random_by_weekday": {str(day): [8] for day in range(1, 8)},
    "buy_keys": {"1": ["one"], "2": ["two"], "3": ["both"]},
}
NOW = [calendar.timegm((2026, 10, 22, 12, 0, 0))]    # the Thursday of the first season's first week


# Stands in for state_store: the saved pass, spending and currencies.
class Store(support.ProfileStore):
    # Nothing saved, nothing spent.
    def __init__(self):
        super().__init__()
        self.passes, self.spent, self.coins = {}, {}, {}    # saved pass per account, spending and balances per item

    # The saved pass, copied as the real store does.
    def get_battle_pass(self, account):
        return {key: dict(value) for key, value in self.passes.get(account, {}).items()}

    # Saves the pass.
    def set_battle_pass(self, account, saved):
        self.passes[account] = saved

    # Everything ever spent of an item.
    def get_res_spent(self, account, item):
        return self.spent.get(item, 0)

    # The currency amounts.
    def get_res_amounts(self, account):
        return dict(self.coins)

    # Changes a currency amount.
    def add_res_amount(self, account, item, count):
        self.coins[item] = self.coins.get(item, 0) + count


STORE = Store()    # the saved accounts
ACHIEVEMENTS = support.stub("features.achievements.rules", note_battle_pass=lambda account, tasks: False)    # nothing new for achievements
WEEKLY = support.stub("features.multiverse.rules", load=lambda account: {"pvp": {}}, best_cycle_stars=lambda pvp: 0)    # no Core Area stars
STUBS = {"state_store": STORE, "clock": support.stub("clock", time=lambda: NOW[0]),    # what the real modules are replaced with
         "features.achievements.rules": ACHIEVEMENTS, "features.multiverse.rules": WEEKLY}
support.forget("features.achievements.rules", "features.multiverse.rules", "features.battle_pass.gate")    # so the stand-in above is the one imported
pass_gate = support.import_with("features.battle_pass.gate", STUBS, json_data=TABLE)    # tested together with the rules
rules = pass_gate.rules    # the rules the gate uses


# The calendar, rewards and tasks.
class RulesTest(unittest.TestCase):
    # A new account in the first week.
    def setUp(self):
        STORE.passes.clear()
        NOW[0] = calendar.timegm((2026, 10, 22, 12, 0, 0))
        self.pass_state, self.tasks = rules.load("a")

    # Saved progress resets by day and week; a new season resets everything.
    def test_resets(self):
        self.tasks.update(d_prog={"3": 1}, w_prog={"4": 1}, s_prog={"6": 1})
        self.pass_state.update(lv=2, week_exp=7)
        rules.save("a", self.pass_state, self.tasks)
        NOW[0] += 86400
        pass_state, tasks = rules.load("a")
        self.assertEqual((tasks["d_prog"], tasks["w_prog"], pass_state["week_exp"]), ({}, {"4": 1}, 7))
        NOW[0] += 7 * 86400
        pass_state, tasks = rules.load("a")
        self.assertEqual((tasks["w_prog"], tasks["s_prog"], pass_state["week_exp"], pass_state["lv"]), ({}, {"6": 1}, 0, 2))
        NOW[0] += rules.CYCLE_DAYS * 86400
        pass_state, tasks = rules.load("a")
        self.assertEqual((tasks["s_prog"], pass_state["lv"]), ({}, 1))
        start, end = rules.cycle_bounds()
        self.assertEqual((start <= NOW[0] < end, end - start), (True, rules.CYCLE_DAYS * 86400))

    # A damaged save without task progress starts the tasks again.
    def test_missing_tasks(self):
        STORE.passes["a"] = {"pass": dict(self.pass_state)}
        self.assertEqual(rules.load("a")[1]["cycle"], self.pass_state["cycle"])

    # Task experience is capped per week; levels use up experience; the top level keeps it.
    def test_experience(self):
        self.assertEqual(rules.add_exp(self.pass_state, 500), 150)
        self.assertEqual((self.pass_state["lv"], self.pass_state["exp"], rules.add_exp(self.pass_state, 5)), (2, 50, 0))
        self.assertEqual(rules.add_exp(self.pass_state, 500, capped=False), 500)
        self.assertEqual((self.pass_state["lv"], self.pass_state["exp"], rules.add_exp(self.pass_state, 0)), (3, 450, 0))
        self.assertEqual(rules.claim_circulate(self.pass_state), (rules.OK, [[2, 5]]))
        self.assertEqual(rules.claim_circulate(self.pass_state), (rules.OK, [[2, 5]]))
        self.assertEqual(rules.claim_circulate(self.pass_state), (rules.REFUSED, []))

    # A request that leaves out its number is refused and changes nothing; it used to raise and drop the connection.
    def test_missing_numbers_are_refused(self):
        before = copy.deepcopy(self.pass_state)
        self.assertEqual(rules.claim_level(self.pass_state, None), (rules.REFUSED, []))
        self.assertEqual(rules.select_reward(self.pass_state, None, 600, False), (rules.REFUSED, []))
        self.assertEqual(rules.buy_levels(self.pass_state, None, 10 ** 6), (rules.REFUSED, 0))
        self.assertEqual(self.pass_state, before)

    # Level rewards need the level, are given once and include the paid ones with the paid tier.
    def test_levels(self):
        self.assertEqual(rules.claim_level(self.pass_state, 2), (rules.REFUSED, []))
        self.assertEqual(rules.claim_level(self.pass_state, 1), (rules.OK, [[1002, 1]]))
        self.assertEqual(rules.claim_level(self.pass_state, 1), (rules.REFUSED, []))
        self.pass_state.update(lv=3, senior=True)
        self.assertEqual(rules.claim_all_levels(self.pass_state), (rules.OK, [[1003, 1], [1004, 1]]))

    # A choose-one reward is taken once per track, with the paid tier for the paid one.
    def test_choices(self):
        self.assertEqual(rules.select_reward(self.pass_state, 2, 600, False), (rules.REFUSED, []))
        self.pass_state["lv"] = 2
        self.assertEqual(rules.select_reward(self.pass_state, 2, 999, False), (rules.REFUSED, []))
        self.assertEqual(rules.select_reward(self.pass_state, 2, 601, True), (rules.REFUSED, []))
        self.assertEqual(rules.select_reward(self.pass_state, 2, 600, False), (rules.OK, [(2010, 1)]))
        self.assertEqual(rules.select_reward(self.pass_state, 2, 600, False), (rules.REFUSED, []))

    # Buying is limited by the top buyable level and the balance.
    def test_buying(self):
        self.assertEqual(rules.buy_levels(self.pass_state, 0, 99), (rules.REFUSED, 0))
        self.assertEqual(rules.buy_levels(self.pass_state, 3, 99), (rules.REFUSED, 0))
        self.assertEqual(rules.buy_levels(self.pass_state, 2, 19), (rules.NOT_ENOUGH_CURRENCY, 0))
        self.assertEqual(rules.buy_levels(self.pass_state, 2, 20), (rules.OK, 20))

    # Tiers must be bought in order; tier experience is not capped.
    def test_tiers(self):
        self.assertEqual((rules.tier_for_key("two"), rules.tier_for_key("none")), (2, None))
        self.assertEqual(rules.buy_tier(self.pass_state, 2)[0], rules.REFUSED)
        self.assertEqual(rules.buy_tier(self.pass_state, 1), (rules.OK, [(3, 6)], 0))
        self.assertEqual(rules.buy_tier(self.pass_state, 2), (rules.OK, [], 500))
        self.assertEqual(rules.buy_tier(self.pass_state, 3)[0], rules.REFUSED)
        self.assertEqual(self.pass_state["week_exp"], 0)
        self.assertEqual(rules.buy_tier(rules._fresh_pass(0, 0), 3)[0], rules.OK)

    # A chest of fate counts towards the day's chest task and completes it; other kinds of event do not.
    # (Nothing counted this kind of task, so the game's real one, 21027, could never be completed.)
    def test_chest_of_fate_task(self):
        with mock.patch.dict(rules.TASKS[8], type=rules.COND_OPEN_FATE_CHEST, value=2):
            self.assertEqual(rules.on_event(self.tasks, rules.COND_DRAW, 5), [])
            self.assertEqual(rules.on_event(self.tasks, rules.COND_OPEN_FATE_CHEST, 1), [8])
            self.assertEqual(rules.state_of(self.tasks, 8), task_states.IN_PROGRESS)
            self.assertEqual(rules.on_event(self.tasks, rules.COND_OPEN_FATE_CHEST, 1), [8])
            self.assertEqual(rules.state_of(self.tasks, 8), task_states.CLAIMABLE)

    # Points and logins are counted from claims and login days; claiming all repeats while claims unlock more.
    def test_tasks(self):
        self.assertEqual([rules.period_of(i) for i in (1, 4, 6, 8, 99)], ["d", "w", "s", "d", None])
        rules.on_login(self.tasks)
        rules.on_login(self.tasks)
        self.assertEqual((rules.progress(self.tasks, 1), rules.progress(self.tasks, 4), rules.progress(self.tasks, 7)), (1, 1, 0))
        self.assertEqual(rules.on_event(self.tasks, rules.COND_COST_ITEM, 5, item=2), [])
        self.assertEqual(rules.on_event(self.tasks, rules.COND_COST_ITEM, 40, item=4), [3])
        self.assertEqual(rules.on_event(self.tasks, rules.COND_DAILY_LOGIN), [])
        self.assertEqual(rules.set_value(self.tasks, rules.COND_COST_HISTORY, 5, item=4), [])
        self.assertEqual(rules.set_value(self.tasks, rules.COND_COST_HISTORY, 5, item=28), [6])
        self.assertEqual(rules.set_value(self.tasks, rules.COND_COST_HISTORY, 4, item=28), [])
        claimed, items = rules.claim_all_tasks(self.pass_state, self.tasks)
        self.assertEqual((claimed, items), ([1, 3, 6, 2], [(1, 9)]))
        self.assertEqual(rules.state_of(self.tasks, 1), task_states.CLAIMED)
        self.assertEqual(rules.claim_task(self.pass_state, self.tasks, 99), (rules.REFUSED, []))
        self.tasks["login_days"].append(0)
        self.assertEqual(rules.claim_task(self.pass_state, self.tasks, 4), (rules.OK, []))
        self.assertEqual((self.tasks["w_points"], rules.task_entry(self.tasks, 5)["state"]), (1, task_states.CLAIMABLE))
        self.assertEqual(len(rules.task_entries(self.tasks)), len(rules.task_ids()))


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


# The messages and what other features call.
class MessagesTest(unittest.TestCase):
    LEVEL, DATA = "gs2c_update_battle_passport_exp_lv", "gs2c_battle_passport_data"    # the messages sent most

    # A new account in the first week, with recorded grants and pushes.
    def setUp(self):
        STORE.passes.clear()
        STORE.spent.clear()
        STORE.coins.clear()
        NOW[0] = calendar.timegm((2026, 10, 22, 12, 0, 0))
        self.player, self.router, self.refreshed = Player(), Router(), []
        services = pass_gate.BattlePassServices(
            grant_items=lambda items, **options: self.player.push("grant", (items, options)),
            push_task=lambda entry: self.player.push("task", entry),
            refresh_achievements=lambda: self.refreshed.append(True),
            push_resources=lambda: self.player.push("resources", None),
            push_resource=lambda item: self.player.push("resource", item))
        self.battle_pass = pass_gate.BattlePass(self.player, services)
        self.battle_pass.register(self.router)

    # Sends one request and returns what was sent for it.
    def ask(self, name, body=None):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.sent()

    # Level claims answer first; without the paid tier the rewards open the pass's own panel.
    def test_level_claims(self):
        self.assertEqual(self.ask("c2gs_get_battle_pass_lv_reward", {"lv": 1}), ["reply", "grant"])
        self.assertEqual(self.player.events[1][1][1], {"source_system_id": awards.FROM_BATTLE_PASS})
        # Claim-all also sends the pass, because the game ignores its answer and would keep showing the old claims.
        self.assertEqual(self.ask("c2gs_one_touch_get_battle_pass_reward"), ["reply", "gs2c_battle_passport_data"])

    # The three requests that used to drop the connection when a field was missing now get an answer.
    def test_requests_with_missing_fields_are_answered(self):
        for name in ("c2gs_get_battle_pass_lv_reward", "c2gs_get_battle_pass_special_reward", "c2gs_buy_battle_pass_grade"):
            self.assertEqual(self.ask(name, {}), ["reply"], name)
            self.assertEqual(self.player.events[0][1]["errcode"], rules.REFUSED, name)

    # Choosing, buying levels and the repeating reward.
    def test_other_claims(self):
        STORE.coins[3] = 20
        self.assertEqual(self.ask("c2gs_buy_battle_pass_grade", {"count": 1}), [self.LEVEL, "resources", "resource", "reply"])
        self.assertEqual(STORE.coins[3], 10)
        self.assertEqual(self.ask("c2gs_buy_battle_pass_grade", {"count": 9}), ["reply"])
        body = {"lv": 2, "reward_id": 600, "is_senior": False}
        self.assertEqual(self.ask("c2gs_get_battle_pass_special_reward", body), ["reply", "grant"])
        self.assertEqual(self.ask("c2gs_get_battle_pass_special_reward", body), ["reply"])
        self.assertEqual(self.ask("c2gs_battle_pass_circulate_reward"), ["reply"])
        pass_state, tasks = rules.load("a")
        pass_state.update(lv=rules.MAX_LV, exp=200)
        rules.save("a", pass_state, tasks)
        self.assertEqual(self.ask("c2gs_battle_pass_circulate_reward"), [self.LEVEL, "reply", "grant"])

    # Task claims push the level and every task before answering; the task screen's claim does the same without answering.
    def test_task_claims(self):
        self.battle_pass.push_pass()
        sent = self.ask("c2gs_get_battle_pass_task_reward")
        self.assertEqual((sent[0], sent[-2:]), (self.LEVEL, ["reply", "grant"]))
        self.player.events.clear()
        self.battle_pass.claim_tasks([1, 99])
        self.assertEqual(self.player.sent()[:2], ["grant", self.LEVEL])

    # Login pushes the pass; before login or on errors the game is told there is none.
    def test_login(self):
        self.battle_pass.push_pass()
        self.assertEqual(self.player.sent(), [self.DATA, "gs2c_daily_random_task"])
        self.assertTrue(self.battle_pass.task_entries())
        self.player.events.clear()
        with mock.patch.object(rules, "load", side_effect=RuntimeError("broken")):
            self.battle_pass.push_pass()
        self.assertEqual((self.player.sent(), self.player.events[-2][1]["id"]), ([self.DATA], 0))
        self.player.account_id = ""
        self.assertEqual(self.battle_pass.task_entries(), [])
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.battle_pass.push_pass()

    # Counting saves and sends only changed tasks, refreshes achievements when they note something and never raises.
    def test_counting(self):
        self.battle_pass.count(rules.COND_COST_ITEM, 40, item=4)
        self.assertEqual(self.player.sent(), ["task"])
        self.player.events.clear()
        self.battle_pass.count(rules.COND_BUILDING_TASK)
        self.assertEqual(self.player.sent(), [])
        with mock.patch.object(ACHIEVEMENTS, "note_battle_pass", return_value=True):
            self.battle_pass.raise_to(rules.COND_DRAW, 3)
        self.assertEqual(self.refreshed, [True])
        with mock.patch.object(ACHIEVEMENTS, "note_battle_pass", side_effect=RuntimeError("broken")):
            self.battle_pass.raise_to(rules.COND_DRAW, 4)
        with mock.patch.object(rules, "load", side_effect=RuntimeError("broken")):
            self.battle_pass.count(rules.COND_DRAW)
            self.battle_pass.sync_spent(28)
        self.player.account_id = ""
        self.player.events.clear()
        self.battle_pass.count(rules.COND_DRAW)
        self.battle_pass.sync_spent(28)
        self.assertEqual(self.player.events, [])

    # The spending task counts from the first time spending is seen.
    def test_spending(self):
        STORE.spent[28] = 100
        self.battle_pass.sync_spent(28)
        self.assertEqual(self.player.sent(), [])
        STORE.spent[28] = 105
        self.battle_pass.sync_spent(28)
        self.assertEqual(self.player.sent(), ["task"])

    # The recharge command unlocks tiers and says what happened.
    def test_products(self):
        self.assertIn("unknown", self.battle_pass.buy_by_key("none"))
        self.assertIn("already owned", self.battle_pass.buy_by_key("two"))
        self.player.events.clear()
        self.assertEqual(self.battle_pass.buy_by_key("one"), "ok")
        self.assertEqual(self.player.sent(), ["grant", self.DATA, self.LEVEL])


if __name__ == "__main__":
    unittest.main()
