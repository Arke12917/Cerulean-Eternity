# Tests of Character Trial (features/character_trial), with a made-up trial table.

import unittest
from unittest import mock

import support
from core.router import Request, Router


# A trial row for character `buddy` on stage `episode`, running from time 0 to `end`.
def row(row_id, buddy, episode, end=10**10):
    return {"id": row_id, "buddy_id": buddy, "episode_id": episode, "start": 0, "end": end, "items": [[3, 1]]}


TABLE = {"rows": [row(1, 7, 100), row(2, 7, 101), row(3, 8, 102), row(4, 7, 103, end=5)]}    # row 4 is over
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: TABLE)    # the trial table
STORE = support.ProfileStore()    # stands in for the saved accounts
CLOCK = support.stub("clock", time=lambda: 1000)    # a fixed moment
rules = support.import_with("features.character_trial.rules", {"gamedata": GAMEDATA, "state_store": STORE, "clock": CLOCK})    # real
trial_gate = support.import_with("features.character_trial.gate", {"state_store": STORE, "clock": CLOCK})    # tested with the rules


# The trial rules.
class RulesTest(unittest.TestCase):
    # A new account that passed stage 100.
    def setUp(self):
        STORE.profiles.clear()
        STORE.get_episodes_passed = lambda account: [100]

    # Only running rows are listed; passing makes one claimable; all of a character's rows are read and claimed together.
    def test_claiming(self):
        self.assertEqual([entry["id"] for entry in rules.list_body("a")["probation_buddy_list"]], [1, 2, 3])
        self.assertEqual(rules.claim("a", 3), (rules.NOT_CLAIMABLE, []))
        self.assertEqual(rules.claim("a", 4), (rules.NOT_RUNNING, []))
        self.assertEqual(rules.claim("a", 1), (rules.OK, [(3, 1)]))
        self.assertEqual(rules.claim("a", 1), (rules.NOT_CLAIMABLE, []))
        self.assertEqual(rules.load("a"), {"read": [1, 2], "claimed": [1, 2]})
        self.assertEqual(rules.entry_for("a", 1)["probation_buddy_data"]["award_status"], rules.GET_AWARD)

    # Reading marks the character's running rows once; rows that are over cannot be read.
    def test_reading(self):
        self.assertEqual(rules.mark_read("a", 2), rules.OK)
        self.assertEqual(rules.mark_read("a", 2), rules.OK)
        self.assertEqual(rules.load("a")["read"], [1, 2])
        self.assertEqual(rules.mark_read("a", 4), rules.NOT_RUNNING)
        self.assertIsNone(rules.entry_for("a", 4))
        self.assertEqual((rules.rows_of_episode(102), rules.rows_of_episode(103)), ([3], []))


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


# The messages, with a stand-in connection.
class MessagesTest(unittest.TestCase):
    # A new account that passed stage 100, and a recorded item grant.
    def setUp(self):
        STORE.profiles.clear()
        STORE.get_episodes_passed = lambda account: [100]
        self.player, self.router = Player(), Router()
        self.trial = trial_gate.CharacterTrial(self.player, lambda items, **options: self.player.push("grant", items))
        self.trial.register(self.router)

    # Sends one request and returns what was sent for it.
    def ask(self, name, **body):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.sent()

    # Items come before the updates and the answer; refusals only answer.
    def test_order(self):
        update = "gs2c_update_probation_buddy_data"
        self.assertEqual(self.ask("c2gs_get_probation_award", id=1), ["grant", update, update, "reply"])
        self.assertEqual(self.ask("c2gs_get_probation_award"), ["reply"])
        self.assertEqual(self.ask("c2gs_probation_buddy_state_change", id=3), [update, "reply"])
        self.assertEqual(self.ask("c2gs_probation_buddy_state_change", id=4), ["reply"])

    # Login list and stage wins; failures are only logged.
    def test_pushes_and_failures(self):
        self.player.events.clear()
        self.trial.push_list()
        self.trial.stage_passed(102)
        self.assertEqual(self.player.sent(), ["gs2c_probation_buddy_list", "gs2c_update_probation_buddy_data"])
        self.player.push = mock.Mock(side_effect=RuntimeError("broken"))
        self.trial.push_list()
        self.trial.stage_passed(102)


if __name__ == "__main__":
    unittest.main()
