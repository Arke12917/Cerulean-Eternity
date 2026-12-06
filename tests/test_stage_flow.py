# Tests of entering, continuing and leaving stages, and finishing story stages (features/stage_flow).

import unittest
from unittest import mock

import support
from features.story_run import tables
from features.story_run.state import CurrentRun

# Made-up story stage rewards: stage 5 gives Seer experience and an item; stage 6 gives nothing;
# stage 7 and the chapter opening stage 201 give an item and a picture (900).
REWARDS = {"vit_to_exp": 10, "nodes": {
    "5": {"cost": 6, "repeat_cost": 3, "first": [[1, 100], [2, 5]], "repeat_": [[1, 0]]},
    "6": {"cost": 0, "repeat_cost": 0, "first": [], "repeat_": []},
    "7": {"cost": 0, "repeat_cost": 0, "first": [[3, 50], [900, 1]], "repeat_": []},
    "201": {"cost": 0, "repeat_cost": 0, "first": [[3, 50], [900, 1]], "repeat_": []}}}


# Stands in for state_store, recording what is changed.
class Store(support.ProfileStore):
    # Nothing changed yet.
    def reset(self):
        self.calls, self.finished = [], set()    # changes in order, and the finished story stages
        self.ex_times = {}                       # EX stage -> its best clear time

    # Finishes a story stage; True the first time.
    def mark_node_finished(self, account, stage):
        first = stage not in self.finished
        self.finished.add(stage)
        return first

    # The finished story stages.
    def get_finished_node_ids(self, account):
        return sorted(self.finished)

    # An EX stage's best clear time, or None when it was never cleared.
    def get_ex_point_best_time(self, account, stage):
        return self.ex_times.get(stage)

    # A history is shortened from 3 events to 2.
    def compact_run_audit(self, account, scope):
        self.calls.append(("compact", scope))
        return (3, 2)

    # Records the other changes by name.
    def __getattr__(self, name):
        if name.startswith(("clear_", "set_active")):
            return lambda account, *args: self.calls.append((name, *args))
        raise AttributeError(name)


STORE = Store()      # the saved account
STORE.reset()
CLOCK = [1000.0]     # the time, which tests move on
# Stands in for features/story_data/storychap.py: side chapter 50 with story stages 9001 and 9002.
SIDE = mock.Mock(NODES={9001: {"point_id": 50, "floor_idx": 2, "tag": "a"}}, CHAPTERS={50: {"tower_id": 5}})
INTRO = mock.Mock(POINT_ID=7)    # stands in for features/new_player_intro/prologue.py, whose intro is stage 7
# What the real modules are replaced with.
STUBS = {"state_store": STORE, "features.story_data.storychap": SIDE, "features.new_player_intro.prologue": INTRO,
         "clock": support.stub("clock", time=lambda: CLOCK[0]), "features.seer_level.seer": support.stub("seer", EXP_ITEM=1),
         "gamedata": support.stub("gamedata", DATA_DIR="data", read_json=lambda path: REWARDS),
         "features.brute_force.data": support.stub("features.brute_force.data", STAGES={60: {}}),
         "features.chapter_lists.gate": support.stub("features.chapter_lists.gate", ChapterTables=None),
         "features.inventory.data": support.stub("features.inventory.data", PICTURE_ACHIEVEMENTS={1146}),
         "features.wardrobe.data": support.stub("features.wardrobe.data", PICTURE_STAGES={900: 5}, ALL_PICTURES={900})}
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.stage_flow." + name for name in ("data", "story_nodes_gate", "exits_gate", "gate")]
STOOD_IN = [name for name in STUBS if name.startswith("features.")]    # the replaced feature modules
support.forget(*MODULES, *STOOD_IN)
nodes_module = support.import_with("features.stage_flow.story_nodes_gate", STUBS)    # story stages
exits_module = support.import_with("features.stage_flow.exits_gate", STUBS)          # leaving
gate_module = support.import_with("features.stage_flow.gate", STUBS)            # the other messages
support.forget(*MODULES, *STOOD_IN)


# A message with fields.
def message(**body):
    return mock.Mock(body=body)


# A stand-in for services that records what is called, in the player's events.
def recorder(player, name):
    return lambda *args, **fields: player.push(name, args)


# Story stages.
class StoryNodesTest(unittest.TestCase):
    # A player with nothing finished.
    def setUp(self):
        STORE.reset()
        CLOCK[0] = 1000.0
        self.player = support.RecordingPlayer()
        self.run_state = CurrentRun()
        chapter_tables = mock.Mock(second=mock.Mock(nodes={201: 0, 203: 0}, next_main={201: 203}, gap_after={201: [202]}, unlocked_by=300),
                                   third=mock.Mock(nodes={}), next_main={4: 5}, gap_after={})
        names = ("grant_items", "refresh_tasks", "push_achievements", "push_progress", "open_systems", "refresh_events")
        self.nodes = nodes_module.StoryNodes(self.player, self.run_state, chapter_tables, nodes_module.StoryNodeServices(
            *(recorder(self.player, name) for name in names), owned_pictures=lambda: []))

    # First clears update tasks and pictures, and add stamina experience; repeats within 20 seconds give nothing.
    def test_rewards(self):
        self.nodes.grant_rewards(5, True)
        self.assertEqual(self.player.sent(), ["refresh_tasks", "open_systems", "refresh_events",
                                              "push_achievements", "grant_items"])
        self.assertEqual(self.player.first("grant_items")[0], [(1, 160), (2, 5)])
        self.player.events.clear()
        CLOCK[0] += 19
        self.nodes.grant_rewards(5, False)
        self.assertEqual(self.player.sent(), [])
        CLOCK[0] += 2
        self.nodes.grant_rewards(5, False)
        self.assertEqual(self.player.first("grant_items")[0], [(1, 30)])
        self.player.events.clear()
        self.nodes.grant_rewards(6, True)
        self.nodes.grant_rewards(8, False)
        self.player.account_id = ""
        self.nodes.grant_rewards(5, True)
        self.assertEqual(self.player.sent(), ["refresh_tasks", "open_systems", "refresh_events"])    # stage 6's first clear only

    # Stage experience follows stamina and how many times it was spent.
    def test_stage_experience(self):
        self.assertEqual(self.nodes.grant_stage_exp(6, 0), 60)
        self.assertEqual(self.nodes.grant_stage_exp(6, 3), 180)
        self.assertEqual(self.nodes.grant_stage_exp(0), 0)
        self.assertEqual(len([e for e in self.player.sent() if e == "grant_items"]), 2)

    # Makes the account own picture 900 once it is given, like the real inventory; `sticks` False is a grant that does not stay saved.
    # Returns the list of owned pictures. Giving anything is recorded as a "grant_items" event holding the items.
    def _track_pictures(self, sticks=True):
        owned = []

        # The stand-in for giving items.
        def grant(items, popup=False):
            self.player.push("grant_items", (items,))
            if sticks:
                owned.extend(item for item, _count in items if item == 900)
        self.nodes._services = self.nodes._services._replace(grant_items=grant, owned_pictures=lambda: list(owned))
        return owned

    # The items given so far, one list per giving.
    def _grants(self):
        return [detail[0] for kind, detail in self.player.events if kind == "grant_items"]

    # A first clear gives its picture once; when the picture is still not owned after it, the clear's check gives it again.
    def test_picture_given_once_and_again(self):
        owned = self._track_pictures()
        self.nodes.grant_rewards(7, True)
        self.assertEqual((self._grants(), owned), ([[(3, 50), (900, 1)]], [900]))
        self.player.events.clear()
        CLOCK[0] += 30
        self._track_pictures(sticks=False)
        self.nodes.grant_rewards(7, True)
        self.assertEqual(self._grants(), [[(3, 50), (900, 1)], [(900, 1)]])
        self.assertTrue(any("given again" in line for line in self.player.lines()))

    # A repeat clear and a clear inside the repeat guard check the picture as well; an owned picture, a stage without one and no account give nothing.
    def test_picture_checked_on_every_clear(self):
        owned = self._track_pictures()
        self.nodes.grant_rewards(7, False)
        self.assertEqual((self._grants(), owned), ([[(900, 1)]], [900]))
        self.player.events.clear()
        self.nodes.grant_rewards(7, False)
        self.nodes.grant_rewards(5, False)
        self.nodes.grant_rewards(5, True)
        self.assertEqual(self._grants(), [[(1, 30)]])    # stage 5's repeat reward only (its first clear is inside the guard); no picture
        self.player.events.clear()
        self.player.account_id = ""
        self.nodes.grant_rewards(7, False)
        self.assertEqual(self.player.sent(), [])

    # A chapter's opening stage is listed as finished from the start, so it is saved and paid once the EX stage that opens the chapter is cleared.
    def test_settle_opening_after_ex_clear(self):
        owned = self._track_pictures()
        self.nodes.settle_openings()
        self.assertEqual((STORE.finished, self.player.sent()), (set(), []))    # the chapter is not open yet
        STORE.ex_times[300] = 120.0
        self.nodes.settle_openings()
        self.assertEqual((STORE.finished, self._grants(), owned), ({201}, [[(3, 50), (900, 1)]], [900]))
        self.assertIn("refresh_tasks", self.player.sent())
        self.player.events.clear()
        self.nodes.settle_openings()
        self.assertEqual(self.player.sent(), [])    # settled once

    # An account that has a stage of the chapter finished has reached the chapter, whatever its EX record says.
    def test_settle_opening_when_chapter_reached(self):
        owned = self._track_pictures()
        STORE.finished.add(203)
        self.nodes.settle_openings()
        self.assertEqual((STORE.finished, owned), ({201, 203}, [900]))

    # Without a chapter to open, an unknown opening EX stage, or an account, nothing is settled.
    def test_settle_opening_nothing_to_settle(self):
        STORE.ex_times[300] = 120.0
        self.nodes._tables.second.unlocked_by = None
        self.nodes.settle_openings()
        self.nodes._tables.third.nodes = {}
        self.player.account_id = ""
        self.nodes.settle_openings()
        self.assertEqual((STORE.finished, self.player.sent()), (set(), []))

    # Finishing unlocks the next stage and the story stages with it, from the stage's chapter.
    def test_finish(self):
        SIDE.unlocks_after.return_value = [9002, 9003]
        for stage, opened in ((201, [201, 203, 202]), (4, [4, 5]), (9001, [9001, 9002, 9003]), (99, [99])):
            self.player.events.clear()
            self.nodes.finish(stage)
            body = self.player.first("gs2c_chapter_node_unlock")
            self.assertEqual([node["node_id"] for node in body["nodes"]], opened)
        SIDE.unlocks_after.return_value = []
        self.player.events.clear()
        self.nodes._on_play_story(message(node_id=9001))
        self.assertEqual(self.player.sent()[0], "reply")
        self.assertIn("gs2c_chapter_node_save", self.player.sent())
        self.player.events.clear()
        self.nodes._on_play_story(mock.Mock(body=None))
        self.assertEqual(self.player.sent(), ["reply"])

    # A side chapter run moves to a story stage; errors sending progress are only logged.
    def test_side_stage(self):
        self.nodes.enter_side_stage(9001)
        self.assertEqual(self.player.sent(), [])
        self.run_state.side_active = True
        self.nodes.enter_side_stage(9001)
        self.assertEqual((self.run_state.node_id, self.run_state.trial_floor, self.player.sent()),
                         (9001, 2, ["push_progress"]))
        self.assertEqual(STORE.calls, [("set_active_run", 10, "point", 50, 9001)])
        self.nodes._services = self.nodes._services._replace(push_progress=mock.Mock(side_effect=KeyError("x")))
        self.nodes.enter_side_stage(9001)
        self.assertIn("failed", self.player.lines()[-1])

    # The story message is registered.
    def test_register(self):
        router = mock.Mock()
        self.nodes.register(router)
        self.assertEqual(router.add.call_args.args[0], "c2gs_chapter_node_play_story")


# Leaving stages.
class ExitsTest(unittest.TestCase):
    # A player in a stage.
    def setUp(self):
        STORE.reset()
        self.player = support.RecordingPlayer()
        self.run_state = CurrentRun()
        self.history = mock.Mock()
        self.history.latest_ch3_stage.return_value = 305
        self.exits = exits_module.StageExits(self.player, self.run_state, self.history, exits_module.ExitServices(
            *(recorder(self.player, name) for name in ("leave", "cleared", "minesweeper", "tome"))))

    # The names of the saved changes.
    def changes(self):
        return [call[0] for call in STORE.calls]

    # Leaving a stage forgets its saves; retrying keeps the run, and an endless run's save is cleared.
    def test_settlement(self):
        self.run_state.enter_point(60)
        self.exits._on_settlement(message(is_again_challenge=True))
        self.assertEqual(self.player.sent(), ["reply", "minesweeper", "tome", "cleared"])
        self.assertEqual((self.run_state.point_id, self.changes()),
                         (60, ["clear_active_run", "clear_cleared_rooms", "clear_infinite_active_run",
                               "clear_curse_ring_active_run"]))
        STORE.reset()
        self.exits._on_settlement(message())
        self.assertEqual((self.run_state.point_id, "clear_infinite_active_run" in self.changes()), (None, False))

    # A chapter run keeps its rooms and shortens its history; a chapter 3 retry remembers the stage reached.
    def test_chapter_settlement(self):
        self.run_state.ch3_active, self.run_state.node_id = True, 301
        self.exits._on_settlement(message(is_again_challenge=True))
        self.assertEqual((self.run_state.ch3_retry_target, STORE.calls),
                         (305, [("clear_active_run",), ("compact", "ch3")]))

    # Errors settling a Tome run or shortening a history are only logged.
    def test_errors(self):
        self.exits._services = self.exits._services._replace(settle_tome=mock.Mock(side_effect=KeyError("x")))
        with mock.patch.object(STORE, "compact_run_audit", side_effect=OSError("bad")):
            self.exits._on_settlement(message())
        self.assertEqual(sum("failed" in line for line in self.player.lines()), 2)

    # Quitting ends the run and keeps endless and Tome saves.
    def test_quit(self):
        self.run_state.enter_point(60)
        self.exits._on_chapter_quit(message(is_player_exit=True))
        self.assertEqual((self.player.first("reply"), self.changes()),
                         ({"err_code": 0}, ["clear_active_run", "clear_cleared_rooms"]))
        STORE.reset()
        self.run_state.ch2_active = True
        self.exits._on_chapter_quit(message())
        self.assertEqual(STORE.calls, [("clear_active_run",), ("compact", "ch2")])
        STORE.reset()
        self.player.account_id = ""
        self.exits._on_chapter_quit(message())
        self.assertEqual(STORE.calls, [])

    # A stage left without a result is forgotten.
    def test_drop(self):
        self.run_state.enter_point(60)
        self.exits.drop_stage_run()
        self.assertEqual(self.player.sent(), ["leave"])
        self.assertEqual(self.changes(), ["clear_active_run", "clear_cleared_rooms", "clear_infinite_active_run"])
        STORE.reset()
        self.player.account_id = ""
        self.exits.drop_stage_run()
        self.assertEqual(STORE.calls, [])

    # Both leaving messages are registered.
    def test_register(self):
        router = mock.Mock()
        self.exits.register(router)
        self.assertEqual(router.add.call_count, 2)


# The other stage messages.
class StageMessagesTest(unittest.TestCase):
    # A player whose chapter 3 stage 302 always restarts.
    def setUp(self):
        STORE.reset()
        SIDE.reset_mock(return_value=True)
        self.player = support.RecordingPlayer()
        self.player.uuid = 0
        self.run_state = CurrentRun()
        self.history = mock.Mock(tables=mock.Mock(ch3=tables.Chapter({301: {}, 302: {}}, "scene_map", {}, [], set())))
        self.history.latest_ch3_stage.return_value = None
        self.fight = None
        self.messages = gate_module.StageMessages(
            self.player, self.run_state, self.history, 101, {302}, gate_module.StageMessageServices(
                build_tower=lambda tower: {"built": tower}, push_progress=recorder(self.player, "progress"),
                fight=lambda: self.fight))

    # The tower list is empty.
    def test_tower_list(self):
        self.messages._on_tower_list(message())
        self.assertEqual(self.player.first("reply"), {"tower_list": []})

    # The intro and side chapters have their own layouts; progress goes before the answer.
    def test_tower_info(self):
        INTRO.tower_info.return_value, SIDE.tower_info.return_value = "intro", "side"
        for point, side, expected in ((7, False, "intro"), (50, True, "side"), (3, False, {"built": 101})):
            self.run_state.point_id, self.run_state.side_active = point, side
            self.player.events.clear()
            self.messages._on_tower_info(message())
            self.assertEqual(self.player.sent(), ["progress", "reply"])
            self.assertEqual(self.player.first("reply")["tower_info"], expected)
        self.assertEqual(self.messages.last_tower, 101)
        self.assertEqual(INTRO.tower_info.call_args.args, (1, 1))

    # A door is answered at once, then handed to the fight server if there is one.
    def test_next_room(self):
        self.messages._on_next_room(message(floor_id=1, room_num=2, tp_dir=3))
        self.assertIn("no live fight session", self.player.lines()[-1])
        self.fight = mock.Mock()
        self.messages._on_next_room(message(floor_id=1, room_num=2, tp_dir=3))
        self.fight.node_exits.handle_tp_next_room_before.assert_called_once_with(1, 2, 3)
        self.fight.node_exits.handle_tp_next_room_before.side_effect = KeyError("x")
        self.messages._on_next_room(message())
        self.assertIn("handoff failed", self.player.lines()[-1])

    # Continuing marks the run, restarts side stages and moves chapter 3 on, restarting stages that always do.
    def test_continue(self):
        self.messages._on_continue(message(tower_id=4))
        self.assertEqual((self.run_state.continuing, self.player.first("reply")), (True, {"errcode": 0, "tower_id": 4}))
        self.assertEqual(STORE.calls[-1], ("set_active_run", 1, "ch1", None, None))
        SIDE.reset_persisted.return_value = 2
        self.run_state.side_active, self.run_state.node_id, self.run_state.point_id = True, 9001, 50
        self.messages._on_continue(message())
        SIDE.reset_persisted.assert_called_once_with("a", 9001)
        self.assertEqual(STORE.calls[-1][2], "point")
        self.run_state.end()
        self.history.latest_ch3_stage.return_value = 302
        self.run_state.ch3_active, self.run_state.node_id = True, 301
        self.messages._on_continue(message())
        self.history.restart_stage.assert_called_once_with(302)
        self.assertEqual((self.run_state.node_id, STORE.calls[-1][2]), (302, "ch3"))
        self.run_state.ch3_active, self.run_state.ch2_active = False, True
        self.player.account_id = ""
        before = len(STORE.calls)
        self.messages._on_continue(message())
        self.assertEqual((len(STORE.calls), self.messages._scope()), (before, "ch2"))

    # All four messages are registered.
    def test_register(self):
        router = mock.Mock()
        self.messages.register(router)
        self.assertEqual(router.add.call_count, 4)


if __name__ == "__main__":
    unittest.main()
