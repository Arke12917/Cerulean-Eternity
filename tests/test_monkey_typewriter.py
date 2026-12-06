# Tests of the Monkey Typewriter (features/monkey_typewriter), with a made-up table of easy numbers.

import unittest
from unittest import mock

import support
from core.router import Request, Router


# Upgrade levels with the given values; each level after the first costs 10 coins.
def levels(*values):
    return [{"level": index + 1, "value": value, "cost": 0 if index == 0 else 10} for index, value in enumerate(values)]


# Overheats after 2 minutes; 1 monkey typing 60 words a minute; a click types 10 words. Question 2 follows question 1.
CONFIG = {"activity_id": 16, "coin_item_id": 36,
          "questions": [{"id": 1, "pre_id": None, "font_count": 100, "task_id": 10, "award_items": [[3, 1]]},
                        {"id": 2, "pre_id": 1, "font_count": 1000, "task_id": 11, "award_items": [[1500, 1]]}],
          "progress_milestones": [{"task_id": 20, "words": 50, "coin_count": 7}],
          "upgrades": {"1": levels(2, 3), "2": levels(0, 5000), "3": levels(10), "4": levels(1), "5": levels(60)}}
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: CONFIG)    # the event table
STORE = support.ProfileStore()    # stands in for the saved accounts; each test adds the functions it needs
CLOCK = support.stub("clock", time=lambda: 1000)    # a fixed moment
rules = support.import_with("features.monkey_typewriter.rules", {"gamedata": GAMEDATA, "state_store": STORE})    # the real rules
gate = support.import_with("features.monkey_typewriter.gate", {"state_store": STORE, "clock": CLOCK})    # tested with the rules


# A typewriter on question 1 with `words` typed, last updated at `at`, cooled at time 0.
def typing(words=0, at=0):
    return {"upgrades": {}, "question_id": 1, "question_state": rules.PARSING, "banked_font": words, "baseline_time": at,
            "overheat_start_time": 0, "lifetime_words": 0}


# The typewriter rules.
class RulesTest(unittest.TestCase):
    # One word a second at the start; the speed bonus is in ten-thousandths.
    def test_speed(self):
        self.assertEqual(rules.words_per_minute({}), 60)
        self.assertEqual(rules.words_per_minute({"2": 2}), 90)
        self.assertEqual(rules.upgrade_value({"1": 99}, rules.OVERHEAT_LIMIT), 3)
        self.assertEqual(rules.upgrade_row(77, 1)["value"], 0)

    # Words build up over time but stop when the typewriter overheats, and the question completes at its target.
    def test_typing_over_time(self):
        state = rules.tick(typing(), 30)
        self.assertEqual((state["banked_font"], state["lifetime_words"]), (30, 30))
        rules.tick(state, 10_000)
        self.assertEqual((state["banked_font"], state["question_state"]), (100, rules.COMPLETE))
        hot = rules.tick(dict(typing(), upgrades={}), 10_000)
        self.assertEqual(hot["banked_font"], 100)
        cold = typing(0, at=500)
        rules.tick(cold, 600)
        self.assertEqual(cold["banked_font"], 0)

    # A click types words up to the target; nothing happens when no question runs.
    def test_clicks(self):
        state = typing(95)
        self.assertEqual(rules.type_by_click(state), (True, True))
        self.assertEqual(rules.type_by_click(state), (False, False))
        self.assertEqual(rules.minutes_running(state, 150), 2)

    # Questions start in order; a finished one stays solved.
    def test_question_order(self):
        state = {"question_id": None, "question_state": None}
        self.assertEqual(rules.can_start(state, 1), (True, False))
        self.assertEqual(rules.can_start(state, 2), (False, False))
        state = {"question_id": 1, "question_state": rules.GAINED_AWARD}
        self.assertEqual(rules.can_start(state, 2), (True, False))
        self.assertTrue(rules.is_solved(state, 1))
        rules.start_question(state, 2, 5)
        self.assertEqual((rules.can_start(state, 2), rules.is_solved(state, 1), rules.is_solved(state, 2)), ((True, True), True, False))

    # Question tasks and word milestones, claimed after catching up; a task listed twice pays twice today.
    def test_tasks_and_claims(self):
        saved, claimed, added = [], set(), []
        STORE.get_monkey_typer_tasks_claimed = lambda account: set(claimed)
        STORE.get_monkey_typer_state = lambda account, activity: typing()
        STORE.mark_monkey_typer_task_claimed = lambda account, task: claimed.add(task)
        STORE.save_monkey_typer_state = lambda account, activity, **state: saved.append(state)
        result = rules.claim_tasks("a", [10, 20, 20, 11, 999], 10_000, lambda item, count: added.append((item, count)))
        self.assertEqual(result, ({3: 1, 36: 7}, [10, 20]))
        self.assertEqual(len(saved), 1)
        entries = rules.task_entries(rules.tick(typing(), 30), set())
        self.assertEqual([entry["progress"][0]["progress"] for entry in entries], [0, 0, 30])

    # A missing table leaves the event empty.
    def test_missing_file(self):
        with mock.patch.object(rules.gamedata, "read_json", side_effect=OSError("gone")):
            self.assertEqual(rules._load(), {})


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


# The messages, with stand-in storage and services.
class TypewriterTest(unittest.TestCase):
    # A new typewriter and 15 coins.
    def setUp(self):
        self.state = {"upgrades": {}, "question_id": None, "question_state": None, "banked_font": 0, "baseline_time": 1000,
                      "overheat_start_time": 1000, "lifetime_words": 0}
        self.coins = {36: 15}
        STORE.get_monkey_typer_state = lambda account, activity: dict(self.state, upgrades=dict(self.state["upgrades"]))
        STORE.save_monkey_typer_state = lambda account, activity, **state: self.state.update(state)
        STORE.get_monkey_typer_tasks_claimed = lambda account: set()
        STORE.get_res_amounts = lambda account: self.coins
        STORE.add_res_amount = lambda account, item, count: self.coins.__setitem__(item, self.coins[item] + count)
        self.player, self.router = Player(), Router()
        push = lambda name: lambda *args: self.player.push(name, args)    # a service that records its use in order
        services = gate.TypewriterServices(push("tasks"), push("resources"), push("counts"), push("resource"))
        self.typewriter = gate.MonkeyTypewriter(self.player, services)
        self.typewriter.register(self.router)

    # Sends one request and returns what was sent for it.
    def ask(self, name, **body):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request("c2gs_monkey_typewriter_" + name, 1, 1, body)))
        return self.player.sent()

    # Starting, clicking to the end, finishing: each sends what changed, and refused requests get no answer.
    def test_a_question(self):
        self.assertEqual(self.ask("parse_question", question_id=2), [])
        self.assertEqual(self.ask("parse_question", question_id=9), [])
        self.assertEqual(self.ask("parse_question", question_id=1), ["reply", "gs2c_monkey_typewriter_info"])
        self.assertEqual(self.ask("get_question_award", question_id=1), [])
        self.state["banked_font"] = 95
        self.assertEqual(self.ask("add_font"), ["reply", "gs2c_monkey_typewriter_info", "tasks"])
        self.assertEqual(self.ask("add_font"), ["reply"])
        self.assertEqual(self.ask("get_question_award", question_id=1), ["reply", "tasks", "gs2c_monkey_typewriter_info"])
        self.assertEqual(self.ask("click_typewriter"), ["reply"])

    # The periodic check reports a finished question and new words.
    def test_collecting(self):
        self.state.update(question_id=1, question_state=rules.PARSING, baseline_time=900, overheat_start_time=900)
        self.assertEqual(self.ask("next_collect_notice"), ["reply", "gs2c_monkey_typewriter_info", "tasks"])
        self.assertEqual(self.ask("next_collect_notice"), ["reply"])

    # Upgrades cost coins, stop at the last level, and refuse unknown types or too few coins.
    def test_upgrades(self):
        self.assertEqual(self.ask("upgrade", upgrade_type=1),
                         ["reply", "resources", "counts", "resource", "gs2c_monkey_typewriter_info"])
        self.assertEqual((self.state["upgrades"], self.coins[36]), ({"1": 2}, 5))
        for upgrade_type in (1, 2, 99):
            self.assertEqual(self.ask("upgrade", upgrade_type=upgrade_type), [])

    # At login the word count and running minutes follow the screen while a question is being typed, and only then.
    # (The notice was never sent, so the game's overheat dot was wrong until the typewriter was opened.)
    def test_login_sends_the_count_of_a_running_question(self):
        self.typewriter.push_login()
        self.assertEqual(self.player.sent(), ["gs2c_monkey_typewriter_info"])
        self.state.update(question_id=1, question_state=rules.PARSING, banked_font=7)
        self.player.events.clear()
        self.typewriter.push_login()
        self.assertEqual(self.player.sent(), ["gs2c_monkey_typewriter_info", "gs2c_monkey_typewriter_font_count_notice"])
        notice = [body for name, body in self.player.events if name == "gs2c_monkey_typewriter_font_count_notice"][0]
        self.assertEqual(notice["font_count"], self.state["banked_font"])

    # Failures are only logged; without an account there is nothing.
    def test_failures_and_login(self):
        self.assertEqual(len(self.typewriter.task_entries()), 3)
        STORE.get_monkey_typer_state = mock.Mock(side_effect=RuntimeError("broken"))
        self.assertEqual(self.ask("click_typewriter"), [])
        self.typewriter.push_screen()
        self.player.push = mock.Mock(side_effect=RuntimeError("broken"))
        self.typewriter.push_word_count(self.state, 1000)
        self.player.account_id = ""
        self.assertEqual((self.typewriter.task_entries(), self.typewriter.claim_tasks([10])), ([], ({}, [])))


if __name__ == "__main__":
    unittest.main()
