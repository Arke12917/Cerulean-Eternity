# Tests of the chapter map lists (features/chapter_lists), with small made-up story tables.

import unittest
from unittest import mock

import support

# Goals of every made-up EX stage: clear it, clear within 180 seconds, within 120 seconds, and with no fallen hero.
GOALS = [{"task_type": 1, "arg": [1, 0]}, {"task_type": 4, "arg": [180, 0]}, {"task_type": 4, "arg": [120, 0]},
         {"task_type": 11, "arg": [0, 0]}]


# Stands in for state_store: finished stages and EX best times.
class Store(support.ProfileStore):
    # Nothing finished.
    def reset(self):
        self.finished, self.best, self.passed = [], {}, []    # finished stages, EX stage -> best time, and cleared stages

    # No opened chests.
    def get_opened_box_ids(self, account):
        return [5]

    # The finished stages.
    def get_finished_node_ids(self, account):
        return list(self.finished)

    # A stage's best time.
    def get_ex_point_best_time(self, account, stage):
        return self.best.get(stage)

    # The cleared stages.
    def get_episodes_passed(self, account):
        return list(self.passed)


STORE = Store()        # the saved progress
STORE.reset()
SIDE = mock.Mock()     # stands in for features/story_data/storychap.py, which has the side chapters
HARD = mock.Mock()     # stands in for features/hard_mode/hardmode.py
SEER = mock.Mock()     # stands in for features/seer_level/seer.py, which knows the Seer level
LIBRARIAN = support.stub("features.head_librarian.data", UNLOCK_ALL_GROUPS=False,    # Head Librarian groups
                         GROUP_OPENING_STAGES={1: 70, 2: 2})
# What the real modules are replaced with.
STUBS = {"state_store": STORE, "features.story_data.storychap": SIDE, "features.hard_mode.hardmode": HARD, "features.head_librarian.data": LIBRARIAN,
         "features.seer_level.seer": SEER}
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.chapter_lists.rules", "features.chapter_lists.unlock", "features.chapter_lists.gate", "features.head_librarian.data"]
support.forget(*MODULES)
lists_gate = support.import_with("features.chapter_lists.gate", STUBS)    # imports the rules
rules = lists_gate.rules                                                  # the ones the gate uses
unlock = lists_gate.unlock
support.forget(*MODULES)

EX = {main.ex_stage: {"star_conditions": GOALS} for main in rules.MAIN_CHAPTERS}    # the made-up EX stages
FIRST, SECOND, THIRD = (main.ex_stage for main in rules.MAIN_CHAPTERS)              # their stage numbers
# Chapter 2: main line 201 -> 203, with story stage 202 after 201.
CHAPTER_TWO = rules.StoryStages({201: {}, 202: {}, 203: {}}, {201: 203, 203: 204}, {201: [202]})
# Chapter 3: stage 301 -> 302.
CHAPTER_THREE = rules.StoryStages({301: {}, 302: {}}, {301: 302}, {})
NONE = rules.StoryStages({}, {}, {})    # a chapter whose data is missing
# The unlock conditions of the chapters of the tests: chapter 2 needs the EX stage of chapter 1, chapter 3 the one of chapter 2,
# and the made-up side chapter 4 the one of chapter 3 and Seer level 26 (the shape of the client's rows).
CONDITIONS = {10011: [],
              10021: [{"type": unlock.EPISODE_PASSED, "param": FIRST, "value": 1}],
              10031: [{"type": unlock.EPISODE_PASSED, "param": SECOND, "value": 1}],
              4: [{"type": unlock.EPISODE_PASSED, "param": THIRD, "value": 1}, {"type": unlock.PLAYER_LEVEL, "param": 0, "value": 26}]}


# Nodes as (stage, state) pairs.
def pairs(nodes):
    return [(node["node_id"], node["state"]) for node in nodes]


# The rules.
class RulesTest(unittest.TestCase):
    # Nothing finished and nothing cleared.
    def setUp(self):
        STORE.reset()

    # Only clearing and time goals count from a best time.
    def test_ex_goals(self):
        self.assertEqual(rules.ex_goals(GOALS, None), [])
        for best, goals in ((100, [1, 1, 1, 0]), (150, [1, 1, 0, 0]), (181, [1, 0, 0, 0])):
            self.assertEqual(rules.ex_goals(GOALS, best), goals)

    # Stars come from the saved best time; other stages have none.
    def test_ex_star_count(self):
        STORE.best = {FIRST: 150}
        self.assertEqual(rules.ex_star_count("a", FIRST, EX), 2)
        self.assertEqual(rules.ex_star_count("", FIRST, EX), 0)
        self.assertIsNone(rules.ex_star_count("a", 5, EX))

    # A listed later chapter completes the one before it; chapter 3 is complete with its last stage.
    def test_main_chapters(self):
        chapters = rules.main_chapters({FIRST: 100}.get, EX, (True, True), 302, {302})
        self.assertEqual([(c["id"], c["complete"]) for c in chapters],
                         [(10011, True), (20011, True), (10021, True), (20021, False), (10031, True),
                          (20031, False)])
        self.assertEqual(chapters[1]["episode_list"][0]["star_staing_state"], [1, 1, 1, 0])
        chapters = rules.main_chapters({}.get, EX, (False, True), None, set())
        self.assertEqual([(c["id"], c["complete"]) for c in chapters],
                         [(10011, False), (20011, False), (10031, False), (20031, False)])

    # Chapter 1 opens the next main stage and the story stages that are not finished yet.
    def test_first_chapter_nodes(self):
        self.assertEqual(rules.first_chapter_nodes([], {1: 3}, {1: [2]}), [])
        self.assertEqual(pairs(rules.first_chapter_nodes([1], {1: 3}, {1: [2]})), [(1, 1), (3, 2), (2, 2)])
        self.assertEqual(pairs(rules.first_chapter_nodes([1, 2, 3], {1: 3}, {1: [2]})), [(1, 1), (2, 1), (3, 1)])

    # A story stage the player skipped stays listed after they play on: the game's map stops at the first stage the list leaves out.
    def test_first_chapter_keeps_skipped_story_stages(self):
        next_main, gap_after = {1: 3, 3: 5, 5: 7}, {1: [2], 3: [4]}
        nodes = rules.first_chapter_nodes([1, 3, 5], next_main, gap_after)
        self.assertEqual(pairs(nodes), [(1, 1), (3, 1), (5, 1), (7, 2), (2, 2), (4, 2)])
        nodes = rules.first_chapter_nodes([1, 2, 3, 5], next_main, gap_after)
        self.assertEqual(pairs(nodes), [(1, 1), (2, 1), (3, 1), (5, 1), (7, 2), (4, 2)])

    # Chapters 2 and 3 count their first stage as finished, and never list a stage chapter 1 already listed.
    def test_add_chapter_nodes(self):
        nodes = []
        self.assertEqual(rules.add_chapter_nodes(nodes, [], CHAPTER_TWO), [201, 203, 202])
        self.assertEqual(pairs(nodes), [(201, 1), (203, 2), (202, 2)])
        nodes = [{"node_id": 201, "state": 1}, {"node_id": 202, "state": 1}]
        self.assertEqual(rules.add_chapter_nodes(nodes, [201], CHAPTER_TWO), [203])

    # A skipped story stage of chapter 2 stays listed once a later stage is finished.
    def test_add_chapter_nodes_keeps_skipped_story_stages(self):
        nodes = []
        self.assertEqual(rules.add_chapter_nodes(nodes, [201, 203], CHAPTER_TWO), [201, 203, 204, 202])
        self.assertEqual(pairs(nodes), [(201, 1), (203, 1), (204, 2), (202, 2)])

    # Extra and side stages are listed once.
    def test_add_finished_and_side(self):
        nodes = [{"node_id": 2, "state": 1}]
        self.assertEqual(rules.add_finished(nodes, [2, 70]), [70])
        SIDE.node_list_states.return_value = [(70, 2), (90, 1), (91, 2), (90, 1)]
        self.assertEqual(rules.add_side_nodes(nodes, set()), [90])
        self.assertEqual(pairs(nodes), [(2, 1), (70, 1), (90, 1), (91, 2)])


# The connection side.
class ChapterListsTest(unittest.TestCase):
    # Nothing finished, with the made-up tables.
    def setUp(self):
        STORE.reset()
        SIDE.reset_mock(side_effect=True)
        HARD.reset_mock()
        SIDE.chapter_entries.return_value, SIDE.ex_entries.return_value = [{"id": 4}, {"id": 8}], []
        SEER.load.return_value = {"lv": 1}
        patcher = mock.patch.object(unlock, "CONDITIONS", {})    # no conditions, unless a test sets them
        patcher.start()
        self.addCleanup(patcher.stop)
        SIDE.node_list_states.return_value = []
        HARD.entries.return_value = [{"id": 9}]
        self.player = support.RecordingPlayer()
        self.lists = lists_gate.ChapterLists(self.player, lists_gate.ChapterTables(
            ex_stages=EX, next_main={1: 3}, gap_after={1: [2]}, second=CHAPTER_TWO, third=CHAPTER_THREE))

    # The chapter list has the main, side and hard mode chapters; without an account, no hard mode.
    def test_chapters(self):
        self.lists.refresh()
        ids = [c["id"] for c in self.player.first("gs2c_chapter_list")["chapter_list"]]
        self.assertEqual(ids, [10011, 20011, 10021, 20021, 10031, 20031, 4, 8, 9])
        self.player.account_id = ""
        self.player.events.clear()
        self.lists.push_chapters()
        self.assertEqual(self.player.first("gs2c_chapter_list")["chapter_list"][-1], {"id": 8})
        self.assertEqual(self.lists.ex_star_count(THIRD), 0)

    # The ids of the chapters the list sent.
    def _listed(self):
        self.player.events.clear()
        self.lists.push_chapters()
        return [c["id"] for c in self.player.first("gs2c_chapter_list")["chapter_list"]]

    # A main line chapter is listed only once its conditions hold: the EX stage before it cleared, and for chapter 4 the Seer level too.
    # The game opens the highest main line chapter of the list as the current one, so a locked chapter must not be in it.
    def test_locked_chapters_are_not_listed(self):
        with mock.patch.object(unlock, "CONDITIONS", CONDITIONS):
            self.assertEqual(self._listed(), [10011, 20011, 20021, 20031, 8, 9])    # nothing cleared: only chapter 1 of the main line
            STORE.best[FIRST] = 100.0
            self.assertEqual(self._listed(), [10011, 20011, 10021, 20021, 20031, 8, 9])
            STORE.passed = [SECOND]    # a cleared stage counts as well as a best time
            self.assertEqual(self._listed(), [10011, 20011, 10021, 20021, 10031, 20031, 8, 9])
            STORE.best[THIRD] = 100.0
            self.assertEqual(self._listed(), [10011, 20011, 10021, 20021, 10031, 20031, 8, 9])    # chapter 4 still needs Seer level 26
            SEER.load.return_value = {"lv": 26}
            self.assertEqual(self._listed(), [10011, 20011, 10021, 20021, 10031, 20031, 4, 8, 9])

    # Without an account nothing is cleared and the level is 1, so only the chapters without conditions are listed.
    def test_no_account_lists_unconditional_chapters(self):
        self.player.account_id = ""
        with mock.patch.object(unlock, "CONDITIONS", CONDITIONS):
            self.assertEqual(self._listed(), [10011, 20011, 20021, 20031, 8])    # and no hard mode, which needs an account

    # A condition type the server cannot check holds, and a missing data file keeps every chapter.
    def test_unknown_conditions_hold(self):
        progress = unlock.Progress(lambda stage: False, 1, set())
        self.assertTrue(unlock.condition_met({"type": 9999, "param": 1, "value": 1}, progress))
        self.assertTrue(unlock.condition_met({"type": unlock.NODE_FINISHED, "param": 7, "value": 1}, progress._replace(finished={7})))
        self.assertFalse(unlock.condition_met({"type": unlock.NODE_FINISHED, "param": 7, "value": 1}, progress))
        with mock.patch.object(unlock.gamedata, "read_json", side_effect=OSError("missing")):
            self.assertEqual(unlock.load_conditions(), {})

    # The stage list joins every chapter, and names the highest listed stage.
    def test_nodes(self):
        STORE.finished = [1]
        self.lists.push_nodes()
        body = self.player.first("gs2c_chapter_node_list")
        self.assertEqual([node["node_id"] for node in body["nodes"]], [1, 3, 2, 201, 203, 202, 301, 302])
        self.assertEqual(body["max_node_id"], 302)

    # With nothing to add, the highest stage is the highest finished one. Head Librarian groups can be listed.
    def test_node_options(self):
        self.lists._tables = self.lists._tables._replace(second=NONE, third=NONE)
        self.lists.push_nodes()
        self.assertEqual(self.player.first("gs2c_chapter_node_list"), {"nodes": [], "max_node_id": 0})
        self.player.events.clear()
        with mock.patch.object(LIBRARIAN, "UNLOCK_ALL_GROUPS", True):
            self.lists.push_nodes()
        self.assertEqual(self.player.first("gs2c_chapter_node_list")["max_node_id"], 70)

    # The opened chests are sent; errors are logged.
    def test_opened_boxes(self):
        self.lists.push_opened_boxes()
        self.assertEqual(self.player.first("gs2c_episode_box_list"), {"box_list": [5]})
        with mock.patch.object(STORE, "get_opened_box_ids", side_effect=OSError("bad")):
            self.lists.push_opened_boxes()
        self.assertIn("failed", self.player.lines()[-1])

    # Errors are logged instead of raised.
    def test_errors(self):
        SIDE.chapter_entries.side_effect = SIDE.node_list_states.side_effect = OSError("bad")
        self.lists.push_chapters()
        self.lists.push_nodes()
        self.assertEqual(sum("failed" in line for line in self.player.lines()), 2)


if __name__ == "__main__":
    unittest.main()
