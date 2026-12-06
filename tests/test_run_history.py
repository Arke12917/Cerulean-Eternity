# Tests of the chapter 1 to 3 run history (features/story_run), with small made-up chapters.

import unittest
from unittest import mock

import support
from features.story_run import tables
from features.story_run.state import CurrentRun


# Stands in for state_store: the saved run history and what the account has done.
class Store(support.ProfileStore):
    # Nothing saved.
    def reset(self):
        self.history, self.cleared, self.finished, self.chests = {}, set(), [], []
        self.active, self.calls = None, []    # the run to resume, and what was changed, in order
        self.floors = []                      # the floors a run has been on

    # A chapter's events.
    def read_run_audit(self, account, scope):
        return list(self.history.get(scope, []))

    # Rewrites a chapter's events.
    def rewrite_run_audit(self, account, scope, events):
        self.history[scope] = list(events)
        self.calls.append(("rewrite", scope))

    # Adds an event.
    def append_run_audit(self, account, kind, floor_id, room_num, scope, node_id, payload):
        self.history.setdefault(scope, []).append({"k": kind, "f": floor_id, "n": node_id, "p": payload})

    # The rooms saved as cleared.
    def get_cleared_room_keys(self, account):
        return set(self.cleared)

    # The finished stages.
    def get_finished_node_ids(self, account):
        return list(self.finished)

    # The opened chests.
    def get_opened_box_ids(self, account):
        return list(self.chests)

    # The floors a run has been on.
    def get_run_scoped_floors(self, account):
        return list(self.floors)

    # The run to resume.
    def get_active_run(self, account):
        return self.active

    # Saves the run to resume.
    def set_active_run(self, account, challenge_type, scope, point, stage):
        self.active = {"chapter": scope, "point_id": point, "entry_node": stage}

    # Records the other changes by name.
    def __getattr__(self, name):
        if name in ("clear_cleared_rooms", "unmark_rooms_cleared", "forget_rooms_scene_vars",
                    "forget_tower_scene_var"):
            return lambda account, *args: self.calls.append((name, *args))
        raise AttributeError(name)


STORE = Store()    # the saved account
STORE.reset()
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.story_run." + name for name in ("slices", "backtrack", "history", "moves")]
support.forget(*MODULES)
history_module = support.import_with("features.story_run.history", {"state_store": STORE})    # imports the rules
moves_module = support.import_with("features.story_run.moves", {"state_store": STORE})        # moves between stages
slices, backtrack = history_module.slices, history_module.backtrack    # the ones the history uses
support.forget(*MODULES)


# A chapter with one floor; `rooms` maps room numbers to room ids.
def chapter(floor, floor_key, rooms, spans, continue_rooms=()):
    nodes = {stage: {floor_key: floor, "first_room_id": first, "last_room_id": last}
             for stage, (first, last) in spans.items()}
    return tables.Chapter(nodes, floor_key, {floor: {number: {"logic_num": room} for number, room in rooms.items()}},
                          [floor], set(continue_rooms))


# Chapter 1: stages 4, 5, 7 and 6 in that order on floor 10; room ids 101 to 104, stage 6 sharing 103.
CH1 = chapter(10, "floor_id", {1: 101, 2: 102, 3: 103, 4: 104},
              {4: (101, 101), 5: (102, 102), 7: (103, 103), 6: (103, 104)}, continue_rooms={104})
# Chapter 2: stages 201 and 202 on floor 20; they share room id 212, and room id 213 only counts when finished.
CH2 = chapter(20, "scene_map", {1: 211, 2: 212, 3: 213}, {201: (211, 212), 202: (212, 213)}, continue_rooms={212})
# Chapter 3: stages 301 and 302 on floor 30, which they share; room 2 belongs to 301.
CH3 = chapter(30, "scene_map", {1: 311, 2: 312}, {301: (311, 312), 302: (312, 312)})
# All three together.
TABLES = tables.HistoryTables(CH1, CH2, CH3, tables.main_line_order(4, {4: 5, 5: 7, 7: 6}),
                              early_finish_rooms={213}, shared_floors=frozenset({30}),
                              room_owner=lambda floor, room: {1: 301, 2: 301}.get(room))


# One history event.
def event(kind, stage=None, floor=None, room=None, **detail):
    return {"k": kind, "n": stage, "f": floor, "r": room, "p": detail}


# A stage picked from the map.
def pick(stage):
    return event("node", stage, event="enter", node_id=stage)


# The tables.
class TablesTest(unittest.TestCase):
    # Chapter 1 is ordered by its main line; unknown scopes have no chapter.
    def test_tables(self):
        self.assertEqual(TABLES.ch1_order, {4: 0, 5: 1, 7: 2, 6: 3})
        self.assertIsNone(TABLES.chapter("point"))
        self.assertEqual((CH1.room_id(10, 2), CH1.room_id(10, 9), CH1.room_id(99, 1)), (102, None, None))


# What counts for the current run.
class SlicesTest(unittest.TestCase):
    # The current run starts after the latest stage pick.
    def test_current_run(self):
        events = [pick(4), event("a"), pick(5), event("b")]
        self.assertEqual(slices.run_start(events), (2, 5))
        self.assertEqual([e["k"] for e in slices.current_run(events)], ["b"])
        self.assertEqual(slices.current_run(events[1:2]), events[1:2])

    # Earlier events count only for stages before the one picked, by main line order in chapter 1.
    def test_cleared_rooms(self):
        events = [event("room_cleared", 4, 10, 1), event("room_cleared", 6, 10, 4), event("room_cleared", None, 10, 3),
                  event("room_cleared", 5, None, 2), pick(7), event("room_cleared", 6, 10, 2)]
        self.assertEqual(slices.cleared_rooms(TABLES, "ch1", events, (False, None)), {(10, 1), (10, 3), (10, 2)})
        self.assertIsNone(slices.cleared_rooms(TABLES, "ch1", [event("room_cleared", None, 10, 1)], (False, None)))

    # Chapter 2's early finish room needs its stage finished.
    def test_early_finish(self):
        events = [pick(202), event("room_cleared", 202, 20, 3)]
        self.assertEqual(slices.cleared_rooms(TABLES, "ch2", events, (False, None)), set())
        events.append(event("node_finished", 202, 20, 3))
        self.assertEqual(slices.cleared_rooms(TABLES, "ch2", events, (False, None)), {(20, 3)})

    # On a shared chapter 3 floor, only an earlier owner's own clear counts, whatever came later.
    def test_shared_floor(self):
        events = [pick(302), event("room_cleared", 301, 30, 1), event("room_cleared", 302, 30, 2),
                  event("room_cleared", 302, 30, 9)]
        self.assertEqual(slices.cleared_rooms(TABLES, "ch3", events, (False, None)), {(30, 1)})
        self.assertEqual(slices.cleared_rooms(TABLES, "ch3", events, (True, 301)), set())

    # The reached stage follows the latest stage change or room entry.
    def test_reached_stage(self):
        self.assertEqual(slices.reached_stage([pick(4)]), 4)
        self.assertEqual(slices.reached_stage([pick(4), event("enter_room", 5), event("enter_room")]), 5)
        self.assertEqual(slices.reached_stage([pick(4), event("enter_room", 5), event("node", node_id=7)]), 7)

    # Doors are named by their rooms, lowest first, and follow the same rule as cleared rooms.
    def test_route_status(self):
        events = [event("route_status", 4, 10, a=3, b=1, open=True), event("route_status", 6, 10, a=1, b=2, open=False),
                  event("route_status", 4, None, a=1, b=2, open=True), event("route_status", 4, 10, a=1), pick(5),
                  event("route_status", 6, 10, a=2, b=3, open=True)]
        self.assertEqual(slices.route_status(TABLES, "ch1", events), {"10:1-3": True, "10:2-3": True})
        self.assertIsNone(slices.route_status(TABLES, "ch1", [event("a")]))


# Backtracking.
class BacktrackTest(unittest.TestCase):
    # Stages and rooms are placed in their chapters; shared rooms count for the latest stage.
    def test_orders(self):
        self.assertEqual([backtrack.stage_order(TABLES, scope, stage) for scope, stage in
                          (("ch1", 7), ("ch2", 202), ("ch2", 999), ("point", 4), ("ch1", None))],
                         [2, 202, None, None, None])
        self.assertEqual(backtrack.ch1_stage_of(TABLES, 10, 103), 6)    # both start there; 6 ends later
        self.assertIsNone(backtrack.ch1_stage_of(TABLES, 10, None))
        self.assertIsNone(backtrack.ch1_stage_of(TABLES, 10, 999))
        self.assertEqual(backtrack.room_order(TABLES, "ch2", 20, 2), 202)
        self.assertEqual((backtrack.room_order(TABLES, "ch1", 10, 3), backtrack.room_order(TABLES, "ch1", 10, 4)),
                         (3, 3))
        self.assertEqual([backtrack.room_order(TABLES, *args) for args in
                          (("ch2", 20, 9), ("ch2", None, 1), ("point", 20, 1))], [None, None, None])

    # A finished earlier stage's last room is found; chapter 3 keeps none.
    def test_finished_end(self):
        self.assertEqual(backtrack.finished_end_order(TABLES, "ch1", 10, 2, [5]), 1)
        self.assertEqual(backtrack.finished_end_order(TABLES, "ch2", 20, 2, [201]), 201)
        for args in (("ch1", 10, 2, []), ("ch3", 30, 2, [301]), ("ch1", 10, 9, [5]), ("ch1", None, 2, [5])):
            self.assertIsNone(backtrack.finished_end_order(TABLES, *args))

    # Everything from the picked stage on is dropped, placed by stage or else by room.
    def test_trim(self):
        events = [event("a", 4), event("b", 7, 10, 3), event("c", None, 10, 4), event("d")]
        trimmed = backtrack.trim(TABLES, "ch1", events, 2, [], set())
        self.assertEqual(([e["k"] for e in trimmed.kept], trimmed.rooms, trimmed.dropped),
                         (["a", "d"], {(10, 3), (10, 4)}, 2))

    # A protected room keeps its events up to its second entry, or all of them with one entry.
    def test_protected(self):
        events = [event("enter_room", 5, 10, 2), event("a", 7, 10, 2), event("enter_room", 7, 10, 2),
                  event("b", 7, 10, 2)]
        trimmed = backtrack.trim(TABLES, "ch1", events, 2, [5], set())
        self.assertEqual(([e["k"] for e in trimmed.kept], trimmed.dropped), (["enter_room", "a"], 2))
        self.assertEqual(backtrack.trim(TABLES, "ch1", events[:2], 2, [5], set()).dropped, 0)

    # Replaying the maze stage clears the maze switches, and unplaced maze rooms go with it.
    def test_maze(self):
        switch = event("scene_var", 4, name="is_enter_maze")
        maze_room = event("a", None, 1011, 1)
        trimmed = backtrack.trim(TABLES, "ch1", [switch, maze_room], 1, [], set())
        self.assertEqual((trimmed.kept, trimmed.dropped), ([], 2))
        self.assertFalse(backtrack.reaches_maze(TABLES, "ch1", 2))
        self.assertFalse(backtrack.reaches_maze(TABLES, "ch2", 0))

    # In chapter 2, opened chests keep their switches, and a room only an earlier stage owns stays with it.
    def test_chapter_two(self):
        chest = event("scene_var", 202, 20, 3, name="55")
        door = event("scene_var", 202, 20, 3, name="door")
        owned = event("a", 202, 20, 1)
        trimmed = backtrack.trim(TABLES, "ch2", [chest, door, owned], 202, [], {55})
        self.assertEqual((trimmed.kept, trimmed.dropped), ([chest, owned], 1))


# The connection side.
class RunHistoryTest(unittest.TestCase):
    # Nothing saved.
    def setUp(self):
        STORE.reset()
        self.player = support.RecordingPlayer()
        self.run_state = CurrentRun()
        self.history = history_module.RunHistory(self.player, self.run_state, TABLES)

    # The furthest chapter 1 floor is the last one in floor order that a run has been on.
    def test_furthest_floor(self):
        STORE.floors = [99]
        self.assertIsNone(self.history.furthest_ch1_floor())
        STORE.floors = [10, 99]
        self.assertEqual(self.history.furthest_ch1_floor(), 10)
        self.player.account_id = ""
        self.assertIsNone(self.history.furthest_ch1_floor())

    # Stages belong to their chapter and floor; others are point runs.
    def test_chapter_of(self):
        self.assertEqual([self.history.chapter_of(stage) for stage in (5, 202, 301, 9, None)],
                         [("ch1", 10), ("ch2", 20), ("ch3", 30), ("point", None), ("point", None)])

    # Without an account or a readable history nothing is known.
    def test_unreadable(self):
        self.player.account_id = ""
        self.assertEqual((self.history.cleared_rooms("ch1"), self.history.route_status("ch1"),
                          self.history.latest_ch3_stage(), self.history.last_position("ch1")), (None,) * 4)
        self.history.record_pick(10, 4, None)
        self.history.trim_from("ch1", 4)
        self.history.restart_stage(301)
        self.assertEqual((STORE.calls, STORE.active), ([], None))
        self.player.account_id = "a"
        with mock.patch.object(STORE, "read_run_audit", side_effect=OSError("bad")):
            self.assertIsNone(self.history.cleared_rooms("ch1"))

    # Reading uses the current run, and a chapter 3 run's own stage.
    def test_reading(self):
        STORE.history["ch1"] = [pick(5), event("room_cleared", 5, 10, 2), event("route_status", 5, 10, a=1, b=2,
                                                                                  open=True)]
        self.assertEqual(self.history.cleared_rooms("ch1"), {(10, 2)})
        self.assertEqual(self.history.route_status("ch1"), {"10:1-2": True})
        self.run_state.ch3_active, self.run_state.node_id = True, 302
        STORE.history["ch3"] = [pick(301), event("room_cleared", 301, 30, 2)]
        self.assertEqual(self.history.cleared_rooms("ch3"), {(30, 2)})

    # The latest chapter 3 stage is the picked one, or a later one reached.
    def test_latest_ch3(self):
        STORE.history["ch3"] = [event("node", node_id=302), pick(302), pick(301), event("node", node_id=302),
                                event("node", node_id=301), event("node", node_id=999), event("a", 302)]
        self.assertEqual(self.history.latest_ch3_stage(), 302)

    # A pick saves the run to resume, backtracks and marks the pick.
    def test_record_pick(self):
        STORE.history["ch3"] = [pick(301), event("a", 302, 30, 2)]
        self.history.record_pick(10, 302, 7)
        self.assertEqual(STORE.active, {"chapter": "ch3", "point_id": 7, "entry_node": 302})
        self.assertEqual([e["n"] for e in STORE.history["ch3"]], [301, 302])
        self.assertIn(("rewrite", "ch3"), STORE.calls)
        self.assertIn("retry reset (ch3)", " ".join(self.player.lines()))

    # A different stage that is not a chapter stage wipes the saved rooms; the same one does not.
    def test_record_point_pick(self):
        self.history.record_pick(1, None, 8)
        self.assertEqual(STORE.calls, [])
        self.history.record_pick(1, None, 8)
        self.assertEqual(STORE.calls, [])
        self.history.record_pick(1, None, 9)
        self.assertEqual(STORE.calls, [("clear_cleared_rooms",)])

    # Chapters 1 and 2 keep their events but forget rooms, except a finished earlier stage's last room.
    def test_trim_keeps_history(self):
        STORE.history["ch1"] = [event("a", 7, 10, 3), event("b", 7, 10, 2)]
        STORE.finished = [5]
        self.history.trim_from("ch1", 5)
        self.assertEqual(len(STORE.history["ch1"]), 2)
        self.assertIn(("unmark_rooms_cleared", {(10, 3), (10, 2)}), STORE.calls)
        self.assertEqual([call for call in STORE.calls if call[0] == "forget_tower_scene_var"],
                         [("forget_tower_scene_var", "is_enter_maze"), ("forget_tower_scene_var", "is_enter_maze2")])
        STORE.calls.clear()
        self.history.trim_from("ch1", 7)
        self.assertIn(("unmark_rooms_cleared", {(10, 3)}), STORE.calls)
        STORE.calls.clear()
        self.history.trim_from("ch1", 6)
        self.history.trim_from("ch1", 999)
        self.history.trim_from("point", 4)
        self.assertEqual(STORE.calls, [])

    # Errors while trimming or marking a pick are only logged.
    def test_errors(self):
        STORE.history["ch3"] = [event("a", 302)]
        with mock.patch.object(STORE, "rewrite_run_audit", side_effect=OSError("bad")), \
                mock.patch.object(STORE, "append_run_audit", side_effect=OSError("bad")):
            self.history.record_pick(10, 302, None)
            self.history.restart_stage(302)
        self.assertEqual(sum("failed" in line for line in self.player.lines()), 4)

    # Restarting a stage backtracks to it and marks it picked again; other stages are ignored.
    def test_restart(self):
        STORE.history["ch3"] = [pick(301), event("a", 302)]
        self.history.restart_stage(302)
        self.assertEqual([(e["k"], e["n"]) for e in STORE.history["ch3"]], [("node", 301), ("node", 302)])
        self.history.restart_stage(999)
        self.assertEqual(len(STORE.history["ch3"]), 2)

    # A resume stands in the last room entered in the current run that the chapter has.
    def test_last_position(self):
        STORE.history["ch3"] = [event("enter_room", 301, 30, 1), pick(302), event("enter_room", 302, 30, 2),
                                event("enter_room", 302, 99, 1), event("a")]
        self.assertEqual(self.history.last_position("ch3"), (30, 2))
        STORE.history["ch3"] = [event("a")]
        self.assertIsNone(self.history.last_position("ch3"))

    # A room with its own continue event is skipped unless something happened there.
    def test_continue_room(self):
        STORE.history["ch1"] = [event("enter_room", 6, 10, 3), event("enter_room", 6, 10, 4)]
        self.assertEqual(self.history.last_position("ch1"), (10, 3))
        self.assertEqual(self.history.skipped_room, 104)
        STORE.cleared = {(10, 4)}
        self.assertEqual(self.history.last_position("ch1"), (10, 4))
        self.assertIsNone(self.history.skipped_room)

    # A skip never crosses into an earlier stage, and chapter 2's early finish room stops counting as cleared.
    def test_skips(self):
        STORE.history["ch1"] = [event("enter_room", 5, 10, 3), event("enter_room", 6, 10, 4)]
        self.assertIsNone(self.history.last_position("ch1"))
        STORE.history["ch2"] = [event("enter_room", 202, 20, 1), event("enter_room", 202, 20, 2),
                                event("enter_room", 202, 20, 3)]
        self.assertEqual(self.history.last_position("ch2"), (20, 1))
        self.assertEqual(self.history.skipped_room, 213)
        self.assertIn(("unmark_rooms_cleared", {(20, 3)}), STORE.calls)


# Moving to a later stage during a fight.
class StageMovesTest(unittest.TestCase):
    # A run in chapter 1, with each chapter's progress screen on its own tower.
    def setUp(self):
        STORE.reset()
        self.player = support.RecordingPlayer()
        self.run_state = CurrentRun()
        history = history_module.RunHistory(self.player, self.run_state, TABLES)
        routes = {"ch1": mock.Mock(tower=101), "ch2": mock.Mock(tower=102)}
        self.pushed = []
        self.moves = moves_module.StageMoves(self.player, self.run_state, history, routes, self.pushed.append)

    # A move is recorded under its chapter and floor, then its tower's progress is sent; chapter 2 marks its run.
    def test_move(self):
        self.moves.move_to(5)
        self.assertEqual((self.run_state.node_id, self.run_state.ch2_active, self.pushed), (5, False, [101]))
        self.assertEqual(STORE.history["ch1"], [{"k": "node", "f": 10, "n": 5,
                                                 "p": {"node_id": 5, "event": "transition"}}])
        self.moves.move_to(202, scope="ch2")
        self.assertEqual((self.run_state.node_id, self.run_state.ch2_active, self.pushed), (202, True, [101, 102]))
        self.assertEqual(STORE.history["ch2"][0]["f"], 20)

    # Stages the chapter does not have change nothing; any other scope counts as chapter 1.
    def test_unknown(self):
        self.moves.move_to(202)
        self.moves.move_to(5, scope="ch2")
        self.assertEqual((self.run_state.node_id, self.pushed), (None, []))
        self.moves.move_to(7, scope="ch3")
        self.assertEqual((list(STORE.history), self.pushed), (["ch1"], [101]))

    # Without an account nothing is saved, and a failed save still sends the screen.
    def test_failures(self):
        with mock.patch.object(STORE, "append_run_audit", side_effect=OSError("disk")):
            self.moves.move_to(5)
        self.assertTrue(any("append failed" in line for line in self.player.lines()))
        self.player.account_id = ""
        self.moves.move_to(7)
        self.assertEqual((STORE.history, self.pushed), ({}, [101, 101]))


if __name__ == "__main__":
    unittest.main()
