# Tests of the tower progress and result screen (features/story_run), with small made-up stages.

import unittest
from unittest import mock

import support
from features.story_run import tables
from features.story_run.state import CurrentRun

# Stands in for features/story_data/storychap.py: side chapter 50 has story stage 9001 on floor 3.
SIDE = support.stub("storychap", NODES={9001: {"point_id": 50, "floor_idx": 3}}, CHAPTER_ID_OF_POINT={50: 77})
INTRO = mock.Mock(POINT_ID=5)    # stands in for features/new_player_intro/prologue.py, whose intro is stage 5
INTRO.route.return_value = {"star_conditions": []}
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.story_run.progress", "features.story_run.progress_rules"]
support.forget(*MODULES)
# The screen, which imports the rules.
progress_module = support.import_with("features.story_run.progress", {"features.story_data.storychap": SIDE, "features.new_player_intro.prologue": INTRO})
rules = progress_module.rules    # the ones the screen uses
support.forget(*MODULES)


# One chapter with a stage on floor 10 or 11.
def chapter(stage, floor_key):
    return tables.Chapter({stage: {floor_key: 11, "floor_idx": 2}}, floor_key, {}, [10, 11], set())


# Chapter 1 stage 4 is on the second floor; chapters 2 and 3 have stages 201 and 301.
TABLES = tables.HistoryTables(chapter(4, "floor_id"), chapter(201, "scene_map"), chapter(301, "scene_map"),
                              {4: 0}, set(), frozenset(), None)
# Episodes 1 to 3 and chapter numbers 11 to 13.
NUMBERS = rules.ChapterNumbers({"ch1": 1, "ch2": 2, "ch3": 3}, {"ch1": 11, "ch2": 12, "ch3": 13})
# A clear goal and a no fallen heroes goal.
GOALS = [{"condition_id": 1, "task_type": 1, "arg": [1]}, {"condition_id": 2, "task_type": 11, "arg": [0]}]
# One stage of each kind, 100 to 108, and side chapter 50. 103 is a co-op boss, 104 a hard mode stage.
STAGES = [(rules.EX, {100: {"parent_chapter_id": 99, "star_conditions": GOALS}}),
          (rules.MATERIAL, {101: {"star_conditions": GOALS}}),
          (rules.WEEKLY, {102: {"star_conditions": []}}), (rules.BOSS, {103: {"joint": True}}),
          (rules.INDEPENDENT, {104: {"hardmode": True, "parent_chapter_id": 88}, 50: {"x": 1}}),
          (rules.TOME, {105: {"x": 1}}), (rules.STELLAR, {106: {"x": 1}}), (rules.ENDLESS, {107: {"x": 1}}),
          (rules.TRIAL, {108: {"x": 1}})]


# The rules.
class RulesTest(unittest.TestCase):
    # A new run.
    def setUp(self):
        self.run_state = CurrentRun()

    # The view of the current run.
    def view(self):
        return rules.view(self.run_state, STAGES, TABLES, (5, {"intro": 1}))

    # Nothing being played has no view.
    def test_nothing(self):
        self.assertIsNone(self.view())

    # Chapter 1 stages use their own floor and numbers; unknown ones count as the first.
    def test_chapter1(self):
        self.run_state.node_id = 999
        seen = self.view()
        self.assertEqual((seen.node, rules.episode_id(seen, NUMBERS), rules.chapter_number(seen, NUMBERS),
                          rules.floor_number(seen, self.run_state, TABLES, 7)), (4, 1, 11, 2))

    # Chapters 2 and 3 send their stage and its floor.
    def test_later_chapters(self):
        for flag, node, scope in (("ch2_active", 201, "ch2"), ("ch3_active", 301, "ch3")):
            self.run_state.end()
            setattr(self.run_state, flag, True)
            self.run_state.node_id = node
            seen = self.view()
            self.assertEqual((seen.chapter, seen.node, rules.episode_id(seen, NUMBERS),
                              rules.chapter_number(seen, NUMBERS),
                              rules.floor_number(seen, self.run_state, TABLES, 7)),
                             (scope, node, NUMBERS.episodes[scope], NUMBERS.chapters[scope], 2))

    # Stages send their own number; EX and hard mode their chapter; the intro its route.
    def test_stages(self):
        for stage, chapter_number, floor in ((100, 99, 1), (104, 88, 1), (102, 0, 1), (105, 0, 7)):
            self.run_state.enter_point(stage)
            seen = self.view()
            self.assertEqual((rules.episode_id(seen, NUMBERS), rules.chapter_number(seen, NUMBERS),
                              rules.floor_number(seen, self.run_state, TABLES, 7), seen.node),
                             (stage, chapter_number, floor, 0))
        self.run_state.enter_point(5)
        self.assertEqual((self.view().row, self.view().is_stage), ({"intro": 1}, True))
        self.run_state.enter_point(777)
        self.run_state.node_id = None
        self.assertIsNone(self.view())

    # A side chapter sends its story stage, floor and chapter.
    def test_side(self):
        self.run_state.point_id, self.run_state.node_id, self.run_state.side_active = 50, 9001, True
        seen = self.view()
        self.assertEqual((rules.episode_id(seen, NUMBERS), rules.chapter_number(seen, NUMBERS),
                          rules.floor_number(seen, self.run_state, TABLES, 7), seen.node), (50, 77, 3, 9001))

    # Goals are numbered from 1; the fallen heroes goal can show other numbers.
    def test_tasks(self):
        tasks = rules.star_tasks(GOALS, 5, 1, 0, None, [3])
        self.assertEqual([(task["index"], task["status"], task["arg"]) for task in tasks],
                         [(1, True, [1]), (2, False, [3])])
        self.assertEqual(rules.cleared(2, 77)["param"], 77)


# The connection side.
class ProgressScreenTest(unittest.TestCase):
    # A screen whose services name their source.
    def setUp(self):
        self.player = support.RecordingPlayer()
        self.run_state = CurrentRun()
        self.tome = mock.Mock(floor=3, quick=False, quick_awards=["tome"])
        self.screen = progress_module.ProgressScreen(
            self.player, self.run_state, mock.Mock(tables=TABLES), NUMBERS, progress_module.ProgressServices(
                stage_tables=lambda: STAGES, battle_squad=lambda: ["squad"], revives=lambda: 2,
                material_awards=lambda: ["material"], stellar_awards=lambda stage: ["stellar"],
                trial_awards=lambda: ["trial"], hard_mode_awards=lambda: ["hard"], joint_awards=lambda: ["joint"],
                tome_run=lambda: self.tome, endless=lambda: (9, {"best": 1})))

    # Sends a screen for a stage and returns its body.
    def send(self, stage, **report):
        self.run_state.enter_point(stage)
        self.player.events.clear()
        self.screen.push(1, **report)
        return self.player.first("gs2c_tower_progress")

    # Material stages show their awards, squad, time and damage once there is a result.
    def test_result(self):
        body = self.send(101)
        self.assertEqual((body["tower_pass"], body["award_list"], body["battle_buddy_data"], body["fight_time"],
                          body["revive_cnt"]), (False, [], ["squad"], 0, 2))
        body = self.send(101, elapsed_time=61.6, damage_record=[1])
        self.assertEqual((body["tower_pass"], body["award_list"], body["fight_time"], body["damage_record"]),
                         (True, ["material"], 62, [1]))

    # Each kind of won stage shows its own awards; others show none.
    def test_awards(self):
        for stage, expected in ((106, ["stellar"]), (108, ["trial"]), (104, ["hard"]), (103, ["joint"]),
                                (102, []), (105, [])):
            self.assertEqual(self.send(stage, point_win_result=True)["award_list"], expected, stage)
        self.tome.quick = True
        self.assertEqual(self.send(105, point_win_result=True)["award_list"], ["tome"])
        self.assertEqual(self.send(105, point_win_result=True, elapsed_time=4)["fight_time"], 4)
        self.assertEqual(self.send(103)["award_list"], [])

    # EX stages show no squad or time; weekly scores and the endless floor are added.
    def test_extras(self):
        body = self.send(100, elapsed_time=9)
        self.assertEqual((body["battle_buddy_data"], body["fight_time"]), ([], 0))
        self.assertEqual(self.send(102, week_fraction={"a": 1})["week_acty_fraction"], {"a": 1})
        self.assertNotIn("week_acty_fraction", self.send(102))
        body = self.send(107)
        self.assertEqual((body["floor_id"], body["infinite_progress"]), (9, {"best": 1}))

    # With nothing played the cleared screen is sent; leaving a side chapter names it.
    def test_cleared(self):
        self.screen.push(1)
        self.assertEqual(self.player.first("gs2c_tower_progress")["param"], 0)
        self.run_state.point_id, self.run_state.node_id, self.run_state.side_active = 50, 9001, True
        self.player.events.clear()
        self.screen.leave()
        self.assertEqual((self.player.first("gs2c_tower_progress")["param"], self.run_state.node_id), (77, None))
        self.player.events.clear()
        self.screen.leave()
        self.assertEqual(self.player.first("gs2c_tower_progress")["param"], 0)

    # The EX result only goes out for the stage being played.
    def test_ex_result(self):
        self.run_state.enter_point(101)
        self.screen.push_ex_result(100, 5)
        self.assertEqual(self.player.sent(), [])
        self.run_state.enter_point(100)
        self.screen._services = self.screen._services._replace(
            stage_tables=lambda: [(rules.EX, {100: {"tower_id": 8, "parent_chapter_id": 1}})])
        self.screen.push_ex_result(100, 5)
        self.assertEqual(self.player.first("gs2c_tower_progress")["tower_id"], 8)

    # Errors are logged instead of raised.
    def test_errors(self):
        self.run_state.enter_point(101)
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.screen.push(1)
        self.screen.push_cleared()
        self.assertEqual(sum("failed" in line for line in self.player.lines()), 2)


if __name__ == "__main__":
    unittest.main()
