# Tests of Enki's Great Escape (features/kitten_escape), with a made-up two-stage table.

import unittest
from unittest import mock

import support
from core import task_states
from core.router import Request, Router

# Stage 2 comes after stage 1; each stage's task pays its reward group.
CONFIG = {"activity_id": "11", "stages": [{"id": 1, "front_id": None, "task_id": 501, "award_group": 7},
                                          {"id": 2, "front_id": 1, "task_id": 502, "award_group": 8}],
          "award_group_items": {"7": [[3, 30]], "8": [[3, 5], [1500, 1]]}}
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: CONFIG)    # the event table
STORE = support.ProfileStore()    # stands in for the saved accounts; each test adds the functions it needs
rules = support.import_with("features.kitten_escape.rules", {"gamedata": GAMEDATA, "state_store": STORE})    # the real rules
kitten_gate = support.import_with("features.kitten_escape.gate", {"state_store": STORE})    # tested with the rules


# The stage and task rules.
class RulesTest(unittest.TestCase):
    # A stage is new when open, not cleared and not looked at.
    def test_stages(self):
        self.assertEqual(rules.stage_list(set(), set()), [{"id": 1, "passed": False, "is_new": True},
                                                          {"id": 2, "passed": False, "is_new": False}])
        self.assertEqual(rules.stage_list({1}, {2})[1], {"id": 2, "passed": False, "is_new": False})
        self.assertTrue(rules.stage_list({1}, set())[1]["is_new"])

    # A cleared stage's task is claimable until claimed.
    def test_tasks(self):
        states = [entry["state"] for entry in rules.task_entries({1, 2}, {501})]
        self.assertEqual(states, [task_states.CLAIMED, task_states.CLAIMABLE])
        self.assertEqual(rules.task_entries(set(), set())[0]["state"], task_states.IN_PROGRESS)

    # Only cleared stages pay; a task listed twice pays twice today (on the bug list), a later request does not.
    def test_claims(self):
        claimed, added = set(), []
        STORE.get_enki_tasks_claimed = lambda account: set(claimed)
        STORE.get_kitten_stages_passed = lambda account, activity: {2}
        STORE.mark_enki_task_claimed = lambda account, task: claimed.add(task)
        result = rules.claim_tasks("a", [501, 502, 502, 9], lambda item, count: added.append((item, count)))
        self.assertEqual(result, ({3: 5, 1500: 1}, [502]))
        self.assertEqual(rules.claim_tasks("a", [502], added.append), ({}, []))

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


# The messages, with stand-in storage.
class KittenTest(unittest.TestCase):
    # A new account.
    def setUp(self):
        self.passed, self.read = set(), set()
        STORE.get_kitten_stages_passed = lambda account, activity: set(self.passed)
        STORE.get_kitten_stages_read = lambda account, activity: set(self.read)
        STORE.mark_kitten_stage_passed = lambda account, activity, stage: self.passed.add(stage)
        STORE.mark_kitten_stage_read = lambda account, activity, stage: self.read.add(stage)
        STORE.get_enki_tasks_claimed = lambda account: set()
        self.player, self.router = Player(), Router()
        self.kitten = kitten_gate.KittenEscape(self.player, lambda: self.player.push("tasks", None))
        self.kitten.register(self.router)

    # Sends one request and returns what was sent for it.
    def ask(self, name, **body):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.sent()

    # Clearing answers, updates the stage and resends tasks; looking only updates the stage; unknown ids get nothing.
    def test_messages(self):
        self.assertEqual(self.ask("c2gs_kitten_escape_complete", id=1), ["reply", "gs2c_kitten_escape_update", "tasks"])
        self.assertEqual(self.ask("c2gs_kitten_escape_clicked_red", id=2), ["reply", "gs2c_kitten_escape_update"])
        self.assertEqual((self.passed, self.read), ({1}, {2}))
        for name in ("c2gs_kitten_escape_complete", "c2gs_kitten_escape_clicked_red"):
            self.assertEqual(self.ask(name, id=9), [])

    # Failures are only logged; without an account there are no tasks or claims.
    def test_failures_and_login(self):
        self.player.events.clear()
        self.kitten.push_stages()
        self.assertEqual(self.player.sent(), ["gs2c_kitten_escape_list"])
        STORE.mark_kitten_stage_passed = mock.Mock(side_effect=RuntimeError("broken"))
        STORE.mark_kitten_stage_read = mock.Mock(side_effect=RuntimeError("broken"))
        self.assertEqual(self.ask("c2gs_kitten_escape_complete", id=1), [])
        self.assertEqual(self.ask("c2gs_kitten_escape_clicked_red", id=1), [])
        STORE.get_kitten_stages_read = mock.Mock(side_effect=RuntimeError("broken"))
        self.kitten.push_stages()
        self.kitten._push_stage(1)
        self.player.account_id = ""
        self.assertEqual((self.kitten.task_entries(), self.kitten.claim_tasks([501])), ([], ({}, [])))


if __name__ == "__main__":
    unittest.main()
