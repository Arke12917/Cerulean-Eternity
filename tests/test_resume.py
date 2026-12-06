# Tests of resuming a saved run (features/story_run), with small made-up chapters.

import unittest
from unittest import mock

import support
from features.story_run import tables
from features.story_run.state import CurrentRun


# Stands in for state_store: the saved run and its history.
class Store(support.ProfileStore):
    # No saved run.
    def reset(self):
        self.run, self.history, self.cleared = None, [], False    # the saved run, its history, and whether dropped

    # The saved run.
    def get_active_run(self, account):
        return self.run

    # Drops it.
    def clear_active_run(self, account):
        self.cleared = True

    # The history of the saved chapter.
    def read_run_audit(self, account, scope):
        return list(self.history)


STORE = Store()    # the saved account
STORE.reset()
# Stands in for features/story_data/storychap.py: side chapter 50 has story stage 9001.
# Its squad rules: stage 4's rule seats a hero, and seating changes the squad into one that says so.
SIDE = support.stub("storychap", CHAPTERS={50: {}}, NODES={9001: {"floor_idx": 3}},
                    stage_rule_key=lambda point, stage, floor: 1000 + stage if stage == 4 else floor,
                    correct_fight_team=lambda point, rule, team: dict(team, seated_by=(point, rule)) if rule == 1004 else team)
# What the real modules are replaced with.
STUBS = {"state_store": STORE, "features.story_data.storychap": SIDE,
         "features.brute_force.data": support.stub("features.brute_force.data", STAGES={60: {}},
                                                   RESUME_CHALLENGE_TYPE=2)}
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.story_run." + name for name in ("resume", "resume_rules", "history", "backtrack", "slices")]
support.forget("features.brute_force.data", *MODULES)
resume_module = support.import_with("features.story_run.resume", STUBS)    # imports the rules
rules = resume_module.resume_rules    # the stage rules
support.forget("features.brute_force.data", *MODULES)


# A chapter of stages on one floor; room numbers are the room ids' last digit.
def chapter(floor_key, spans):
    rooms = {number: {"logic_num": 100 + number} for number in range(1, 10)}
    nodes = {stage: {floor_key: 1, "first_room_id": first, "last_room_id": last, "floor_idx": 4, "tag": "t"}
             for stage, (first, last) in spans.items()}
    return tables.Chapter(nodes, floor_key, {1: rooms}, [1], set())


# Chapter 1: stage 4 ends in room 103, where stage 5 starts.
CH1 = chapter("floor_id", {4: (101, 103), 5: (103, 105)})
CH2 = chapter("scene_map", {201: (101, 103), 202: (103, 105)})    # chapter 2, shaped the same
CH3 = chapter("scene_map", {301: (101, 103), 302: (103, 105)})    # chapter 3, likewise
# All three.
TABLES = tables.HistoryTables(CH1, CH2, CH3, {4: 0, 5: 1}, set(), frozenset(), None)
MAIN_LINE = {4: 5}    # chapter 1's main line


# One history event.
def event(kind, stage=None, room=None, **detail):
    return {"k": kind, "n": stage, "f": None if room is None else 1, "r": room, "p": detail}


# The stage rules.
class RulesTest(unittest.TestCase):
    # Chapter 1 takes the later of the saved stage and the room's stage; unknown saved stages count as none.
    def test_chapter1(self):
        done = lambda floor, number: True
        self.assertEqual(rules.chapter1(TABLES, 4, None, MAIN_LINE, done), 4)
        self.assertIsNone(rules.chapter1(TABLES, 999, None, MAIN_LINE, done))
        self.assertEqual(rules.chapter1(TABLES, 4, (1, 5), MAIN_LINE, done), 5)
        self.assertEqual(rules.chapter1(TABLES, 5, (1, 1), MAIN_LINE, done), 5)
        self.assertEqual(rules.chapter1(TABLES, None, (1, 9), MAIN_LINE, done), None)

    # In a shared first room with nothing done, chapter 1 means the stage before.
    def test_chapter1_boundary(self):
        self.assertEqual(rules.chapter1(TABLES, None, (1, 3), MAIN_LINE, lambda floor, number: False), 4)
        self.assertEqual(rules.chapter1(TABLES, None, (1, 3), MAIN_LINE, lambda floor, number: True), 5)
        self.assertEqual(rules.chapter1(TABLES, None, (1, 3), {}, lambda floor, number: False), 5)

    # Chapter 2 follows the last entry's stage, else cleared rooms, and then the last room's later stage.
    def test_chapter2(self):
        progressed = lambda floor, number: False
        self.assertEqual(rules.chapter2(TABLES, None, [event("room_cleared", room=2)], progressed), (201, None))
        self.assertEqual(rules.chapter2(TABLES, 202, [event("room_cleared", room=2)], progressed), (202, None))
        self.assertEqual(rules.chapter2(TABLES, 201, [event("enter_room", 201, 4)], progressed), (202, 201))
        self.assertEqual(rules.chapter2(TABLES, 201, [event("enter_room", 201, 3)], progressed), (201, None))
        self.assertEqual(rules.chapter2(TABLES, 201, [event("enter_room", 201, 3)],
                                        lambda floor, number: True), (202, 201))
        self.assertEqual(rules.chapter2(TABLES, 201, [event("enter_room", 999, 9)], progressed), (201, None))
        self.assertEqual(rules.chapter2(TABLES, None, [], progressed), (None, None))

    # Chapter 3 follows the last entry or stage change, else cleared rooms.
    def test_chapter3(self):
        self.assertEqual(rules.chapter3(TABLES, 301, [event("enter_room", 302, 4)]), 302)
        self.assertEqual(rules.chapter3(TABLES, 301, [event("node", node_id=302)]), 302)
        self.assertEqual(rules.chapter3(TABLES, None, [event("node", 302, node_id=7)]), 302)
        self.assertEqual(rules.chapter3(TABLES, 301, [event("enter_room", 7, 4), event("room_cleared", room=4)]),
                         302)
        self.assertIsNone(rules.chapter3(TABLES, None, [event("a")]))


# The connection side.
class ResumeTest(unittest.TestCase):
    # A new connection with recorded services.
    def setUp(self):
        STORE.reset()
        self.player = support.RecordingPlayer()
        self.run_state = CurrentRun()
        self.history = mock.Mock(tables=TABLES)
        self.history.last_position.return_value = None
        self.history.room_progressed.return_value = True
        self.sent = []    # towers offered
        routes = {"ch1": resume_module.ChapterRoute(1, 0, set()), "ch2": resume_module.ChapterRoute(2, 22, set()),
                  "ch3": resume_module.ChapterRoute(3, 33, {302})}
        self.resume = resume_module.RunResume(
            self.player, self.run_state, self.history, routes, MAIN_LINE, resume_module.ResumeServices(
                stage_tables=lambda: [{50: {"tower_id": 500}, 70: {"tower_id": 700}}],
                push_progress=self.sent.append))

    # Saves a run.
    def save(self, scope, point=None, node=None, kind=None):
        STORE.run = {"chapter": scope, "point_id": point, "entry_node": node, "challenge_type": kind}

    # A resumed chapter 1 stage gets its trial stage and floor, and the squad its rule seats (the hero that joined on the way);
    # a stage whose rule changes nothing keeps the squad it had.
    def test_chapter1_squad_seated(self):
        self.resume._routes["ch1"] = resume_module.ChapterRoute(1, 10, set())
        self.run_state.last_team = {"buddys": [1]}
        self.save("ch1", node=4)
        self.resume.restore()
        self.assertEqual((self.run_state.trial_point_id, self.run_state.trial_floor, self.run_state.team),
                         (10, 4, {"buddys": [1], "seated_by": (10, 1004)}))
        self.assertEqual(self.run_state.last_team, {"buddys": [1]})
        self.run_state.end()
        self.run_state.team = None
        self.save("ch1", node=5)
        self.resume.restore()
        self.assertEqual(self.run_state.team, {"buddys": [1]})

    # A saved stage is entered with its type and the last squad, and offered.
    def test_stage(self):
        self.run_state.last_team = {"buddys": [1]}
        self.save("point", 70, kind=8)
        self.resume.restore()
        self.assertEqual((self.run_state.point_id, self.run_state.challenge_type, self.run_state.team, self.sent),
                         (70, 8, {"buddys": [1]}, [700]))

    # Endless stages, unoffered types and missing runs are left alone; unknown stages are dropped.
    def test_stage_refused(self):
        for scope, point, kind in (("point", 60, 1), ("point", 70, 17), ("point", None, 1), ("ch9", 70, 1)):
            self.save(scope, point, kind=kind)
            self.resume.restore()
        STORE.run = None
        self.resume.restore()
        self.assertEqual((self.sent, STORE.cleared), ([], False))
        self.save("point", 71)
        self.resume.restore()
        self.assertTrue(STORE.cleared)

    # A side chapter needs its story stage.
    def test_side_chapter(self):
        self.save("point", 50, node=9001, kind=10)
        self.resume.restore_stage()
        self.assertEqual((self.run_state.side_active, self.run_state.node_id, self.run_state.trial_floor),
                         (True, 9001, 3))
        self.run_state.end()
        self.save("point", 50, node=1)
        self.resume.restore_stage()
        self.assertEqual((STORE.cleared, self.run_state.point_id, self.sent), (True, None, [500]))

    # Chapters set their flags, trial stage and floor, and offer their tower.
    def test_chapters(self):
        self.save("ch1", node=4)
        self.resume.restore()
        self.assertEqual((self.run_state.node_id, self.run_state.challenge_type, self.sent), (4, 10, [1]))
        STORE.history = [event("enter_room", 201, 4)]
        self.save("ch2", node=201, kind=1)
        self.run_state.end()
        self.resume.restore()
        self.assertEqual((self.run_state.node_id, self.run_state.ch2_active, self.run_state.ch2_first_enter,
                          self.run_state.trial_floor, self.run_state.trial_point_id), (202, True, True, 4, 22))
        self.assertIn("later stage", " ".join(self.player.lines()))
        STORE.history = [event("enter_room", 302, 4)]
        self.save("ch3", node=301)
        self.run_state.end()
        self.resume.restore()
        self.history.restart_stage.assert_called_once_with(302)
        self.assertEqual((self.run_state.ch3_active, self.sent), (True, [1, 2, 3]))

    # A restored stage or endless run, or no account, stops a chapter resume; no stage at all drops the run.
    def test_chapter_refused(self):
        self.save("ch1", node=999)
        self.run_state.point_id = 5
        self.resume.restore_chapter()
        self.run_state.point_id, self.run_state.challenge_type = None, 2
        self.resume.restore_chapter()
        self.player.account_id = ""
        self.resume.restore()
        self.assertEqual((STORE.cleared, self.sent), (False, []))
        self.player.account_id, self.run_state.challenge_type = "a", 1
        self.resume.restore_chapter()
        self.assertTrue(STORE.cleared)

    # An unreadable history keeps the saved stage; chapter 1's boundary then counts nothing as done.
    def test_errors(self):
        self.save("ch3", node=301)
        with mock.patch.object(STORE, "read_run_audit", side_effect=OSError("bad")):
            self.resume.restore()
            self.history.room_progressed.return_value = False
            self.history.last_position.return_value = (1, 3)
            self.run_state.end()
            self.save("ch1")
            self.resume.restore()
        self.assertEqual((self.run_state.node_id, self.sent), (4, [3, 1]))
        self.resume._services = self.resume._services._replace(push_progress=mock.Mock(side_effect=KeyError("x")))
        self.run_state.end()
        self.resume.restore()
        self.assertIn("restore push failed", self.player.lines()[-1])


if __name__ == "__main__":
    unittest.main()
