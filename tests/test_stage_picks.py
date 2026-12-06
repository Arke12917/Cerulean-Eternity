# Tests of picking a stage (features/stage_flow) and counting its stamina (features/stamina).

import unittest
from collections import namedtuple
from unittest import mock

import support
from features.story_run import tables
from features.story_run.state import CurrentRun


# Stands in for state_store, recording saved runs.
class Store(support.ProfileStore):
    # Nothing saved.
    def reset(self):
        self.profiles, self.active, self.finished = {}, [], [4]    # saved runs, and finished story stages

    # Records the run to resume.
    def set_active_run(self, *run):
        self.active.append(run)

    # The finished story stages.
    def get_finished_node_ids(self, account):
        return list(self.finished)


STORE = Store()    # the saved account
STORE.reset()
# Stands in for features/story_data/storychap.py: side chapter 50 has story stage 9001.
SIDE = mock.Mock(NODES={9001: {"point_id": 50, "floor_idx": 2, "tag": "a"}}, CHAPTERS={50: {"tower_id": 5}})
SIDE_STAGE = mock.Mock()    # stands in for features/story_data/sidestory.py
BUMPS = mock.Mock()         # stands in for the achievement counters
# Made-up stamina costs: stage 7 is a version episode, which always spends its first clear cost.
COSTS = {"points": {"7": {"type": 21, "cost": [8, 4]}, "8": {"type": 0, "cost": [8, 4]}}}
# What the real modules are replaced with.
STUBS = {"state_store": STORE, "features.story_data.storychap": SIDE, "features.story_data.sidestory": SIDE_STAGE,
         "gamedata": support.stub("gamedata", DATA_DIR="data", read_json=lambda path: COSTS),
         "features.achievements.rules": support.stub("features.achievements.rules", bump=BUMPS),
         "features.battle_pass.rules": support.stub("features.battle_pass.rules", COND_COST_ITEM=1027),
         "features.inventory.data": support.stub("features.inventory.data", CLARITY_ITEM=4),
         "features.stage_flow.data": support.stub("features.stage_flow.data",
                                                  STAGE_REWARDS={4: {"cost": 6, "repeat_cost": 3},
                                                                 5: {"cost": 6, "repeat_cost": 3}}),
         "features.stage_flow.story_nodes_gate": support.stub("features.stage_flow.story_nodes_gate", SIDE_RUN=10)}
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.stage_flow.picks_gate", "features.stamina.data", "features.stamina.gate"]
STOOD_IN = [name for name in STUBS if name.startswith("features.")]    # the replaced feature modules
support.forget(*MODULES, *STOOD_IN)
picks_module = support.import_with("features.stage_flow.picks_gate", STUBS)    # stage picks
stamina_module = support.import_with("features.stamina.gate", STUBS)           # stamina counting
support.forget(*MODULES, *STOOD_IN)


# A chapter whose stages are on floor index 3.
def chapter(*stages):
    return tables.Chapter({stage: {"floor_idx": 3} for stage in stages}, "floor_id", {}, [], set())


# Chapter 1 has stages 4 and 5, chapter 2 stage 201, chapter 3 stages 301 and 302.
TABLES = tables.HistoryTables(chapter(4, 5), chapter(201), chapter(301, 302), {4: 0}, set(), frozenset(), None)
# A chapter's numbers, as features/story_run/resume.ChapterRoute holds them.
ChapterRoute = namedtuple("ChapterRoute", "tower trial_stage always_fresh")
# Chapter towers 1 to 3, with trial stages 11, none and 33.
ROUTES = {"ch1": ChapterRoute(1, 11, set()), "ch2": ChapterRoute(2, 0, set()), "ch3": ChapterRoute(3, 33, set())}
SQUAD = {"buddys": [{"buddy_id": 1}]}    # a squad with a character


# Picking stages.
class PicksTest(unittest.TestCase):
    # A player with one kind of stage, 70, whose hook is recorded and can refuse.
    def setUp(self):
        STORE.reset()
        SIDE.correct_fight_team.reset_mock(return_value=True, side_effect=True)
        SIDE.correct_fight_team.side_effect = lambda point, floor, squad: squad
        SIDE.reset_persisted.return_value = 0
        self.player = support.RecordingPlayer()
        self.run_state = CurrentRun()
        self.history = mock.Mock(tables=TABLES)
        self.refuse = None
        self.hooked = []
        services = picks_module.PickServices(
            count_borrow=mock.Mock(), count_stamina=mock.Mock(), count_story_stamina=mock.Mock(),
            kinds=lambda: [({70: {"tower_id": 7}}, self.hook), ({71: {"tower_id": 8}}, None)],
            forget_minesweeper=mock.Mock())
        self.picks = picks_module.StagePicks(self.player, self.run_state, self.history, ROUTES, 4, services)

    # The made-up stage's hook.
    def hook(self, stage, row, body):
        self.hooked.append(stage)
        return self.refuse

    # Picks and returns the answer.
    def pick(self, **body):
        self.player.events.clear()
        self.picks._on_pick(mock.Mock(body=body))
        return self.player.first("reply")

    # A stage sets up its feature, saves the squad and the run, and answers its tower; a refusal answers its code.
    def test_stage(self):
        self.assertEqual(self.pick(point_id=70, type=1, fight_team=SQUAD), {"errcode": 0, "tower_id": 7})
        self.assertEqual((self.run_state.point_id, self.hooked, self.run_state.team, self.run_state.last_team),
                         (70, [70], SQUAD, SQUAD))
        self.history.record_pick.assert_called_with(1, None, 70)
        self.refuse = 9
        self.assertEqual(self.pick(point_id=70), {"errcode": 9})
        self.assertEqual(self.pick(point_id=71, fight_team={"buddys": []})["tower_id"], 8)
        self.assertEqual(self.run_state.last_team, SQUAD)

    # Chapter picks need the chapter pick type; others are played as stages, then chapter 1.
    def test_chapters(self):
        self.assertEqual(self.pick(node_id=201, type=10)["tower_id"], 2)
        self.assertEqual((self.run_state.ch2_active, self.run_state.ch2_first_enter, self.run_state.trial_point_id,
                          self.run_state.trial_floor, self.run_state.ch2_retry_stage), (True, True, None, 3, 201))
        self.assertEqual(self.pick(node_id=301, type=10)["tower_id"], 3)
        self.assertEqual((self.run_state.ch2_active, self.run_state.ch3_active, self.run_state.trial_point_id),
                         (False, True, 33))
        self.assertEqual(self.pick(node_id=201, point_id=70, type=1)["tower_id"], 7)

    # Chapter 1 plays unknown stages as its first.
    def test_chapter1(self):
        self.assertEqual(self.pick(node_id=5)["tower_id"], 1)
        self.assertEqual((self.run_state.node_id, self.run_state.trial_point_id), (5, 11))
        self.pick(node_id=999)
        self.assertEqual(self.run_state.node_id, 4)
        self.assertIn("unknown node_id=999", " ".join(self.player.lines()))

    # A side chapter uses its floor's squad, starts fresh and is saved for resuming.
    def test_side(self):
        fixed = {"buddys": [{"buddy_id": 2}]}
        SIDE.correct_fight_team.side_effect = lambda point, floor, squad: fixed
        self.assertEqual(self.pick(node_id=9001, type=10, fight_team=SQUAD)["tower_id"], 5)
        self.assertEqual((self.run_state.team, self.run_state.side_active, self.run_state.point_id,
                          self.run_state.trial_floor), (fixed, True, 50, 2))
        self.assertEqual(STORE.active, [("a", 10, "point", 50, 9001)])
        self.player.account_id = ""
        SIDE.correct_fight_team.side_effect = lambda point, floor, squad: squad
        self.pick(node_id=9001, type=10)
        self.assertEqual(len(STORE.active), 1)

    # A chapter 3 retry restarts at the later stage reached, once.
    def test_retry(self):
        self.run_state.ch3_retry_target = 302
        self.pick(node_id=301, type=10)
        self.assertEqual((self.run_state.node_id, self.run_state.ch3_retry_target), (302, None))
        self.run_state.ch3_retry_target = 301
        self.pick(node_id=302, type=10)
        self.assertEqual(self.run_state.node_id, 302)

    # A squad that cannot be saved is only logged.
    def test_save_error(self):
        with mock.patch.object(STORE, "update_profile", side_effect=OSError("bad")):
            self.pick(point_id=71, fight_team=SQUAD)
        self.assertIn("persist last_fight_team failed", " ".join(self.player.lines()))

    # A side stage keeps the pick's values, starts fresh and drops a Minesweeper battle.
    def test_independent(self):
        SIDE_STAGE.reset_persisted.return_value = 1
        self.picks.start_independent(5, {"sidestory": True}, {"args": [1]})
        self.picks.start_independent(6, {}, {})
        self.assertEqual((self.run_state.battle_args, SIDE_STAGE.reset_persisted.call_count,
                          self.picks._services.forget_minesweeper.call_count), ([], 1, 2))

    # The pick message is registered.
    def test_register(self):
        router = mock.Mock()
        self.picks.register(router)
        self.assertEqual(router.add.call_args.args[0], "c2gs_challenge_episode")


# Counting stamina.
class StaminaTest(unittest.TestCase):
    # A player with recorded counts.
    def setUp(self):
        STORE.reset()
        BUMPS.reset_mock()
        self.player = support.RecordingPlayer()
        self.counted, self.pushed, self.event_counts = [], [], []
        self.stamina = stamina_module.StaminaUse(self.player, stamina_module.StaminaServices(
            lambda condition, amount, item=None: self.counted.append((condition, amount, item)),
            self.pushed.append, self.event_counts.append))

    # Version episodes spend their first cost, other stages their repeat cost, times the multiple.
    def test_stages(self):
        for stage, multi in ((7, 2), (8, 0), (9, 1), ("x", 1), (None, 1)):
            self.stamina.count_stage(stage, multi)
        self.assertEqual(self.counted, [(1027, 16, 4), (1027, 4, 4)])
        self.assertEqual(self.event_counts, [16, 4])    # the event's Clarity tasks count the same amounts

    # Story stages spend the first clear cost until finished; without an account nothing.
    def test_story_stages(self):
        self.stamina.count_story_stage(5)
        self.stamina.count_story_stage(4)
        self.stamina.count_story_stage(6)
        self.assertEqual([amount for _c, amount, _i in self.counted], [6, 3])
        self.assertEqual((BUMPS.call_count, self.pushed), (2, [{1027}, {1027}]))
        self.player.account_id = ""
        self.stamina.count_story_stage(5)
        self.stamina.count_stage(8)
        self.assertEqual((len(self.counted), BUMPS.call_count), (3, 2))

    # Without the table, nothing is counted.
    def test_unreadable(self):
        name = "features.stamina.data"
        broken = support.stub("gamedata", DATA_DIR="data", read_json=mock.Mock(side_effect=OSError("missing")))
        support.forget(name)
        with mock.patch("builtins.print"):
            empty = support.import_with(name, {"gamedata": broken})
        support.forget(name)
        self.assertEqual(empty.COSTS, {})


if __name__ == "__main__":
    unittest.main()
