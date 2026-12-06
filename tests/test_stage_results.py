# Tests of what a cleared stage does: star goals, merged rewards, hard mode, the Trial of Prophecy and Cut Grass.

import unittest
from unittest import mock

import support
from core import star_conditions as stars
from core.stage_result import StageResult

# A clear in 90 seconds with one fallen hero, two hits and a script count of 3 for goal 7.
CLEAR = StageResult(90, None, 1, 2, {7: 3})


# A star goal of one kind with one number.
def goal(kind, number=0, condition=7):
    return {"task_type": kind, "arg": [number, 0], "condition_id": condition}


TRIAL = mock.Mock()       # stands in for features/trial_of_prophecy/trial.py
TRIAL.routes.return_value = {100: {"tower_id": 5, "star_conditions": [goal(1), goal(4, 60), goal(11, 1)]}}
HARDMODE = mock.Mock()    # stands in for features/hard_mode/hardmode.py
GRASS = [(11001, 1, 2, "Edge", "Easy", 0, 0)]    # one Cut Grass stage
# What the real modules are replaced with.
STUBS = {"features.trial_of_prophecy.trial": TRIAL, "features.hard_mode.hardmode": HARDMODE, "gamedata": support.stub("gamedata", table=lambda name: GRASS)}
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.trial_of_prophecy.gate", "features.hard_mode.gate", "features.cut_grass.gate"]
support.forget(*MODULES)
trial_gate = support.import_with("features.trial_of_prophecy.gate", STUBS)    # the Trial of Prophecy
hard_gate = support.import_with("features.hard_mode.gate", STUBS)             # hard mode
grass_gate = support.import_with("features.cut_grass.gate", STUBS)            # Cut Grass
support.forget(*MODULES)
awards = hard_gate.awards    # the shared reward helpers


# Star goals and merged rewards.
class StarConditionTest(unittest.TestCase):
    # Each kind of goal compares its own number from the clear.
    def test_met(self):
        for condition, expected in ((goal(1), True), (goal(4, 90), True), (goal(4, 89), False),
                                    (goal(11, 1), True), (goal(11, 0), False), (goal(2, 2), True),
                                    (goal(2, 1), False), (goal(5, 3), True), (goal(5, 4), False),
                                    (goal(99), False)):
            self.assertEqual(stars.met(condition, 90, 1, 2, {7: 3}), expected, condition)

    # No goal is met without a clear time; no-skill and script-failure goals are met on any clear (a listed oddity).
    def test_special(self):
        self.assertFalse(stars.met(goal(1), None))
        for kind in (7, 55):
            self.assertTrue(stars.met(goal(kind), 1))

    # The first three goals become bits.
    def test_mask(self):
        goals = [goal(1), goal(4, 60), goal(11, 1), goal(1)]
        self.assertEqual(stars.mask(goals, CLEAR), 0b101)
        self.assertEqual(stars.mask([], CLEAR), 0)

    # Rewards of the same item add up, in item order.
    def test_merged(self):
        self.assertEqual(awards.merged([[5, 1], [2, 3], [5, 4]]), [(2, 3), (5, 5)])


# A stand-in for the rest of the server that records what a clear touches.
class Recorder:
    # Records into the player's events.
    def __init__(self, player):
        self.player = player    # where calls are recorded

    # A service that records its name and arguments.
    def __call__(self, name):
        return lambda *args, **fields: self.player.push(name, (args, fields))


# The Trial of Prophecy.
class TrialTest(unittest.TestCase):
    # A new trial with recorded services.
    def setUp(self):
        TRIAL.reset_mock(side_effect=True)
        self.player = support.RecordingPlayer()
        record = Recorder(self.player)
        self.trial = trial_gate.TrialOfProphecy(self.player, trial_gate.TrialServices(
            episode_passed=lambda stage: True, grant_items=record("grant"), push_progress=record("progress"),
            push_journeys=record("journeys")))
        TRIAL.entries.return_value = [{"id": 1, "star": 7, "condition_open": True, "front_open": True},
                                      {"id": 2, "star": 0, "condition_open": True, "front_open": False}]
        TRIAL.record_result.return_value = {"rewards": [[2, 5], [2, 5]], "new_bits": [0], "changed": [1, 2]}

    # A win saves the stars, gives merged rewards, then sends the result, changed stages and journeys.
    def test_win(self):
        self.trial.finish(100, True, CLEAR)
        self.assertEqual(TRIAL.record_result.call_args.args[2], 0b101)
        self.assertEqual(self.player.sent(), ["grant", "progress", "gs2c_climbing_tower_update",
                                              "gs2c_climbing_tower_update", "journeys"])
        self.assertEqual(self.trial.last_awards, [{"id": 2, "count": 10, "uuid": 0}])
        self.assertEqual(self.player.first("progress")[1]["elapsed_time"], 90)

    # Unknown stages do nothing; a loss only clears the last rewards.
    def test_loss(self):
        self.trial.last_awards = ["old"]
        self.trial.finish(999, True, CLEAR)
        self.assertEqual(self.trial.last_awards, ["old"])
        self.trial.finish(100, False)
        self.assertEqual((self.trial.last_awards, self.player.sent()), ([], []))
        TRIAL.record_result.assert_not_called()

    # No rewards means no grant; a failing result screen is only logged.
    def test_errors(self):
        TRIAL.record_result.return_value = {"rewards": [], "new_bits": [], "changed": []}
        self.trial._services = self.trial._services._replace(push_progress=mock.Mock(side_effect=KeyError("x")))
        self.trial.finish(100, True, CLEAR)
        self.assertEqual(self.player.sent(), ["journeys"])
        TRIAL.entries.side_effect = OSError("bad")
        self.trial.push_list()
        TRIAL.entry.side_effect = OSError("bad")
        self.trial._push_stage(1)
        self.assertEqual(sum("failed" in line for line in self.player.lines()), 3)

    # The list names the open and starred stages; nothing without an account.
    def test_list(self):
        self.trial.push_list()
        self.assertIn("open=[1], stars={1: 7}", self.player.lines()[-1])
        self.player.account_id = ""
        self.player.events.clear()
        self.trial.push_list()
        self.assertEqual(self.player.events, [])

    # Both note messages are answered with success.
    def test_notes(self):
        router = mock.Mock()
        self.trial.register(router)
        for call in router.add.call_args_list:
            request = mock.Mock(body={})
            request.name = call.args[0]
            call.args[1](request)
        self.assertEqual([detail for kind, detail in self.player.events if kind == "reply"], [{"errcode": 0}] * 2)


# Hard mode and Cut Grass.
class HardModeAndCutGrassTest(unittest.TestCase):
    # A clear saves its stars, re-checks achievements, gives rewards, then sends the result and chapter list.
    def test_hard_mode(self):
        HARDMODE.reset_mock()
        HARDMODE.record_result.return_value = {"rewards": [[3, 1]], "new_bits": [0]}
        player = support.RecordingPlayer()
        record = Recorder(player)
        hard = hard_gate.HardMode(player, hard_gate.HardModeServices(
            grant_items=record("grant"), push_achievements=record("achievements"), push_progress=record("progress"),
            push_chapter_list=record("chapters")))
        hard.stage_cleared(1, {"tower_id": 5, "star_conditions": [goal(1)]}, CLEAR)
        self.assertEqual(player.sent(), ["achievements", "grant", "progress", "chapters"])
        self.assertEqual(hard.last_awards, [{"id": 3, "count": 1, "uuid": 0}])
        HARDMODE.record_result.return_value = {"rewards": [], "new_bits": []}
        hard._services = hard._services._replace(push_progress=mock.Mock(side_effect=KeyError("x")))
        hard.stage_cleared(1, {"tower_id": 5, "star_conditions": [goal(1)]}, CLEAR)
        self.assertEqual((hard.last_awards, "failed" in " ".join(player.lines())), ([], True))

    # Every Cut Grass stage is open with nothing recorded.
    def test_cut_grass(self):
        player = support.RecordingPlayer()
        grass_gate.push_stages(player)
        body = player.first("gs2c_cut_grass_epi_list")
        self.assertEqual((body["cut_grass_list"][0]["cut_grass_id"], body["star_num"], body["star_box_list"]),
                         (11001, 0, []))
        player.push = mock.Mock(side_effect=RuntimeError("gone"))
        grass_gate.push_stages(player)
        self.assertIn("failed", player.lines()[-1])


if __name__ == "__main__":
    unittest.main()
