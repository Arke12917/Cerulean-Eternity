# Tests of the hub cutscene events (features/journey_events), with a made-up event table.

import contextlib
import io
import unittest
from unittest import mock

import support
from core import node_states
from core.router import Request, Router

# Made-up events, one per case.
# 1 opens after stage 10 and finishes after stage 11.
# 2 waits for event 3, and 3 finishes stage 30.
# 4 is switched off, 5 has a gate type nobody knows, 6 opens on a passed EX stage and 7 has a broken gate.
TABLE = {"events": {
    "1": {"gate": {"type": "node_finished", "node_id": 10}, "finish_gate": {"type": "node_finished", "node_id": 11}},
    "2": {"gate": {"type": "node_finished", "node_id": 10}, "pre_event_id": 3},
    "3": {"gate": {"type": "node_finished", "node_id": 10}, "related_node_id": 30},
    "4": {"gate": None, "ship_disabled": True},
    "5": {"gate": {"type": "new_kind"}},
    "6": {"gate": {"type": "episode_passed", "episode_id": 500}},
    "7": {"gate": {"type": "journey_event_finished"}},
}}
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: TABLE)    # stands in for the data reader
STORE = support.ProfileStore()    # stands in for the saved accounts
TRIAL = support.stub("trial", load=lambda account: {}, rec=lambda saved, episode: {"passed": False})    # no trial passes
STUBS = {"gamedata": GAMEDATA, "state_store": STORE, "features.trial_of_prophecy.trial": TRIAL}    # what the real modules are replaced with
with contextlib.redirect_stdout(io.StringIO()):
    events_gate = support.import_with("features.journey_events.gate", STUBS)    # tested together with the rules
rules = events_gate.rules    # the rules the gate uses


# Gives the stand-in storage a new account that has finished `nodes`; returns the finished events and stages.
def fresh_account(nodes):
    saved = {"events": [], "nodes": list(nodes)}    # what the account has finished
    STORE.get_finished_node_ids = lambda account: list(saved["nodes"])
    STORE.get_finished_journey_event_ids = lambda account: list(saved["events"])
    STORE.mark_journey_event_finished = lambda account, event: saved["events"].append(event)
    STORE.mark_node_finished = lambda account, node: saved["nodes"].append(node) or True
    STORE.get_ex_point_best_time = lambda account, point: None
    STORE.get_episodes_passed = lambda account: []
    return saved


# The event states.
class StatesTest(unittest.TestCase):
    # Each kind of gate, the pre-event and the switched-off, unknown and broken cases.
    def test_gates(self):
        fresh_account([10])
        lines = []
        states = rules.states("a", lines.append)
        self.assertEqual(states, {1: rules.UNDER_WAY, 2: rules.NOT_OPEN, 3: rules.UNDER_WAY, 4: rules.NOT_OPEN,
                                  5: rules.NOT_OPEN, 6: rules.NOT_OPEN, 7: rules.NOT_OPEN})
        self.assertTrue(any("new_kind" in line for line in lines))
        self.assertTrue(any("gate eval failed" in line for line in lines))

    # A met finish gate is saved, a finished pre-event opens the next one, and any of three records passes a stage.
    def test_progress(self):
        saved = fresh_account([10, 11])
        saved["events"].append(3)
        self.assertEqual(rules.states("a", print_nothing)[1], rules.COMPLETE)
        self.assertEqual(saved["events"], [3, 1])
        self.assertEqual(rules.states("a", print_nothing)[2], rules.UNDER_WAY)
        STORE.get_ex_point_best_time = lambda account, point: 12
        self.assertEqual(rules.states("a", print_nothing)[6], rules.UNDER_WAY)
        STORE.get_ex_point_best_time = lambda account, point: None
        STORE.get_episodes_passed = lambda account: [500]
        self.assertEqual(rules.states("a", print_nothing)[6], rules.UNDER_WAY)
        STORE.get_episodes_passed = lambda account: []
        with mock.patch.object(rules.trial, "rec", lambda saved_trial, episode: {"passed": True}):
            self.assertEqual(rules.states("a", print_nothing)[6], rules.UNDER_WAY)

    # Nothing for no account; an unreadable table is empty.
    def test_empty(self):
        self.assertEqual(rules.states("", print_nothing), {})
        self.assertFalse(rules.gate_met("a", None, print_nothing))
        broken = support.stub("gamedata", DATA_DIR="data", read_json=mock.Mock(side_effect=OSError("missing")))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            empty = support.import_with("features.journey_events.rules", {**STUBS, "gamedata": broken})
        self.assertEqual(empty.EVENTS, {})
        self.assertIn("WARNING", output.getvalue())


# A log that keeps nothing.
def print_nothing(text):
    pass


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


# The messages, with a stand-in connection and story.
class MessagesTest(unittest.TestCase):
    LIST, UPDATE = "gs2c_scene_journey_event_list", "gs2c_scene_journey_event_update"    # the two messages sent

    # A new account past stage 10, and a story that records what it is asked to do.
    def setUp(self):
        self.saved, self.player, self.router = fresh_account([10]), Player(), Router()
        services = events_gate.JourneyServices(
            grant_node_rewards=lambda node, first: self.player.push("rewards", (node, first)),
            push_node_unlock=lambda payload: self.player.push("unlock", payload),
            next_main_node=lambda node: 31)
        self.events = events_gate.JourneyEvents(self.player, services)
        self.events.register(self.router)

    # Sends one finish message and returns what was sent for it.
    def finish(self, body):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request("c2gs_scene_journey_event_finish", 1, 1, body)))
        return self.player.sent()

    # An event with a linked stage finishes it once and unlocks the next one.
    def test_linked_stage(self):
        self.assertEqual(self.finish({"scene_journey_event_id": 3}), ["reply", self.UPDATE, "rewards", "unlock", self.LIST])
        unlock = next(detail for kind, detail in self.player.events if kind == "unlock")
        self.assertEqual(unlock["nodes"], [{"node_id": 30, "state": node_states.FINISHED},
                                           {"node_id": 31, "state": node_states.UNLOCKED}])
        self.assertEqual(self.finish({"scene_journey_event_id": 3}), ["reply"])    # already finished: nothing more

    # An event that is closed (its gate is not met), unknown or switched off cannot be finished by a message.
    # It used to be saved as finished, and a linked stage was finished with its rewards.
    def test_events_not_under_way_are_not_finished(self):
        for event_id in (2, 4, 5, 99, "x"):    # 2 waits for event 3; 4 is off; 5's gate is unknown
            self.assertEqual(self.finish({"scene_journey_event_id": event_id}), ["reply"], event_id)
        self.assertEqual((self.saved["events"], self.saved["nodes"]), ([], [10]))

    # Without a next stage only the finished one is shown; a message without an id is only answered.
    def test_edges(self):
        self.events._services = self.events._services._replace(next_main_node=lambda node: None)
        self.finish({"scene_journey_event_id": 3})
        unlock = next(detail for kind, detail in self.player.events if kind == "unlock")
        self.assertEqual(len(unlock["nodes"]), 1)
        self.assertEqual(self.finish({}), ["reply"])
        self.assertEqual(self.finish(None), ["reply"])
        self.player.account_id = ""
        self.assertEqual(self.finish({"scene_journey_event_id": 1}), ["reply"])

    # The fight server's refresh sends the list; failures are only logged; an empty table sends nothing.
    def test_refresh_and_failures(self):
        self.events.refresh()
        self.assertEqual(self.player.sent(), [self.LIST])
        self.player.push = mock.Mock(side_effect=RuntimeError("broken"))
        self.events.push_list()
        self.events._push_state(1, rules.COMPLETE)
        self.player.push.reset_mock()
        with mock.patch.dict(rules.EVENTS, {}, clear=True):
            self.events.push_list()
        self.player.push.assert_not_called()


if __name__ == "__main__":
    unittest.main()
