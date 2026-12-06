# Tests of the story node exits of one fight (features/chapter_nodes/fight_exits and its chapter parts), with made-up chapters.

import types
import unittest
from unittest import mock

import support

# The made-up chapter 1: node 4 holds the rooms 101 to 103 and node 5 the rooms 103 to 105 of floor 10, so room 103 is shared.
NODE_TO_FLOOR = {4: {"floor_id": 10, "first_room_id": 101, "last_room_id": 103},
                 5: {"floor_id": 10, "first_room_id": 103, "last_room_id": 105}}
# The made-up chapter 1 tables.
CH1 = support.stub("features.story_data.chapter1", NODE_TO_FLOOR=NODE_TO_FLOOR, FLOOR_ORDER=[10, 11],
                   NEXT_MAIN_NODE_ID={4: 5}, STORY_LINE_GAP_NODE_AFTER={5: [9]}, MAP_CONNECT={})
# The made-up chapter 2: nodes 20 and 21 in a chain, and room 202 of floor 20 ends early.
CH2 = support.stub("features.story_data.chapter2", PREMATURE_FINISH_ROOMS={202}, STORY=mock.Mock(
    floor_order=[20], next_main={20: 21}, gap_after={21: [29]}, map_connect={20: {1: {"logic_num": 201}, 2: {"logic_num": 202}}}))
# The made-up chapter 3: nodes 30 and 31 in a chain on a morph floor, where 31's first room is inside 30's range.
CH3 = support.stub("features.story_data.chapter3", MORPH_FLOORS={30}, STORY=mock.Mock(
    floor_order=[30], next_main={30: 31}, gap_after={31: [39]},
    node_floors={30: {"scene_map": 30, "first_room_num": 1, "first_room_id": 301},
                 31: {"scene_map": 30, "first_room_num": 2, "first_room_id": 302}}))
# The made-up rooms: floor 10 holds rooms 1 to 5 with logic numbers 101 to 105, and floor 20 rooms 1 and 2.
ROOMS = support.stub("features.fight_rooms.data", CH2_OWNERS={(20, 1): 20, (20, 2): 20}, ch2_last_room=lambda node: {20: (20, 2)}.get(node),
                     MAP_CONNECT={10: {n: {"logic_num": 100 + n} for n in range(1, 6)},
                                  20: {1: {"logic_num": 201}, 2: {"logic_num": 202}}})
# The made-up node tables of the chapters.
NODES = support.stub(
    "features.chapter_nodes.data", NODE_CHAIN_INDEX={4: 0, 5: 1}, LAST_ROOM_ID_TO_NODE={103: (4, "a")},
    CHAPTER2=mock.Mock(last_room_to_node={202: (20, "c")}), _ch3_shared_first_room_pred=lambda node: 30 if node == 31 else None,
    NODE_SETTLE_ON_TP={(10, 3, 2): {"node_id": 4, "tag": "a", "chapter": "ch1"},
                       (20, 2, 1): {"node_id": 20, "tag": "c", "chapter": "ch2"},
                       (30, 1, 1): {"node_id": 30, "tag": "d", "chapter": "ch3"}})
# The made-up room script tables: scene "S" has a settle area and a continue recovery.
SCRIPT_INDEX = support.stub("features.room_scripts.index", SETTLE_AREAS={"S": True}, CONTINUE_RECOVERY={"S": {"v": 1}})
# The made-up room script settings: how long a continue is recent, and where a scene starts.
SCRIPT_DATA = support.stub("features.room_scripts.data", CONTINUE_RECOVERY_SECONDS=60, CONTINUE_START_POSITIONS={"S": (1, 2)})
# The made-up storage, which records what is saved.
STATE = mock.Mock()
STATE.get_finished_node_ids.return_value = []
STATE.mark_node_finished.return_value = True
# What the real modules are replaced with.
STUBS = {"features.story_data.chapter1": CH1, "features.story_data.chapter2": CH2, "features.story_data.chapter3": CH3,
         "features.fight_rooms.data": ROOMS, "features.chapter_nodes.data": NODES, "features.room_scripts.index": SCRIPT_INDEX,
         "features.room_scripts.data": SCRIPT_DATA, "state_store": STATE, "core.seri": support.stub("core.seri", pack=lambda: b"")}
# The modules of the exits, which are forgotten around the import.
MODULES = ["features.chapter_nodes.fight_exits", "features.chapter_nodes.fight_exits_ch2", "features.chapter_nodes.fight_exits_ch3"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_exits = support.import_with("features.chapter_nodes.fight_exits", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session holding where the player is and what the exits have saved.
class FakeFight(support.RecordingPlayer):
    NODE_EXIT_STORY_MAX_WAIT_SECONDS = 30    # the cap the real session has

    # Starts on floor 10, room 1, playing chapter 1 node 4 with a gate session that records what it is told.
    def __init__(self):
        super().__init__("a")
        self.scene_state = self    # the scene state, which here is the fake itself
        self.current_floor_id = 10    # the floor the player is on
        self.current_room_num = 1    # the room the player is in
        self._ch1_node_id = 4    # the chapter 1 node being played
        self._ch2_node_id = None    # the chapter 2 node being played
        self._ch3_node_id = None    # the chapter 3 node being played
        self._cleared_rooms = set()    # the rooms cleared this session
        self._node_save_pushed_this_session = set()    # the nodes whose save was pushed
        self._story_active = False    # whether a story is playing
        self._pending_node_exit = None    # the exit waiting for a story to end
        self._pending_node_exit_defer_started = None    # when that wait began
        self._tp_settle_hint = None    # the client's hint of which floor a crossing is on
        self._fresh_node_entry = False    # whether the node was just entered
        self._run_is_genuine_continue = False    # whether the run is a continue
        self._ch3_floor_cumulative = False    # whether chapter 3's floor-cumulative mode is on
        self._ch3_no_backward_tp = None    # the transition chapter 3 must not take back
        self._ch3_fc_entry = None    # chapter 3's floor-cumulative entry node
        self._node_continue_seen = True    # whether the continue was seen
        self._fresh_entry_ts = None    # when the node was entered
        self._born_pos_override_applied_slids = set()    # the scenes whose start was moved
        self.fight_end_seen = False    # whether the room's fight has ended
        self.scene = "S"    # the scene the player is in
        self.audited = []    # the audit events
        self.pushed_rooms = []    # the room tp pushes
        self.gate = mock.Mock()    # the gate session
        self.gate.run_state.node_id = 0
        self.ss = None    # the side story machine
        # The scene sync, which records the wall clearing push the exits make.
        self.scene_sync = types.SimpleNamespace(_push_clear_onenter_managed_walls=lambda: self.pushed_rooms.append("walls"))
        # The room transitions, which record the pushes the exits make.
        self.transitions = types.SimpleNamespace(
            _push_create_room_tp_points=lambda: self.pushed_rooms.append("tp"),
            _push_room_pass_status=lambda state: self.pushed_rooms.append(("pass", state)))

    # The stage machine, which is this made-up session itself, as it answers the calls.
    @property
    def stage_machine(self):
        return self

    # The side story machine, of which there is none unless a test sets one.
    def _ss_machine(self):
        return self.ss

    # The gate session.
    def _gate_session(self):
        return self.gate

    # The scene the player is in.
    def _current_scene_logic_id(self):
        return self.scene

    # The run audit, which is this made-up session itself, as it records the audit calls.
    @property
    def run_audit(self):
        return self

    # What kind of run this is: chapter 2, chapter 1 or neither.
    def _audit_scope(self):
        return "ch2" if self._ch2_node_id else "ch1" if self._ch1_node_id else None

    # Records an audit event.
    def _audit(self, kind, data=None):
        self.audited.append((kind, data))

    # Records the air wave group close.
    def _maybe_queue_air_wave_group_close(self, floor, room, why):
        self.pushed_rooms.append(("air", why))


# The node exits' behaviour.
class NodeExitsTest(unittest.TestCase):
    # Starts exits on a fresh fight and forgets what the storage recorded.
    def setUp(self):
        STATE.reset_mock()
        STATE.get_finished_node_ids.return_value = []
        STATE.mark_node_finished.return_value = True
        self.fight = FakeFight()
        self.exits = fight_exits.NodeExits(self.fight)

    # A room two nodes share belongs to the later one; a room outside every range belongs to none.
    def test_node_of_room(self):
        node_of = fight_exits.NodeExits._resolve_node_for_room_logic_num
        self.assertEqual(node_of(10, 102), 4)
        self.assertEqual(node_of(10, 103), 5)
        self.assertIsNone(node_of(10, 999))
        self.assertIsNone(node_of(11, 102))

    # A room's logic number defaults to the current room, and an unknown room gives none.
    def test_room_logic_num(self):
        self.assertEqual(self.exits._room_logic_num(), 101)
        self.assertEqual(self.exits._room_logic_num(10, 4), 104)
        self.assertIsNone(self.exits._room_logic_num(10, 99))

    # A crossing settles the node of its door: the floor comes from the hint when it matches, else from the floor order.
    def test_settle_node(self):
        self.assertEqual(self.exits._resolve_tp_settle_node(1, 3, 2)["node_id"], 4)
        self.assertIsNone(self.exits._resolve_tp_settle_node(2, 3, 2))
        self.fight._tp_settle_hint = {"room_num": 3, "tp_dir": 2, "floor_id": 10}
        self.assertEqual(self.exits._resolve_tp_settle_node(2, 3, 2)["node_id"], 4)
        self.fight._tp_settle_hint = {"room_num": 9, "tp_dir": 2, "floor_id": 10}
        self.fight._ch2_node_id = 20
        self.assertEqual(self.exits._resolve_tp_settle_node(1, 2, 1)["node_id"], 20)
        self.fight._ch2_node_id, self.fight._ch3_node_id = None, 30
        self.assertEqual(self.exits._resolve_tp_settle_node(1, 1, 1)["node_id"], 30)
        self.assertIsNone(self.exits._resolve_tp_settle_node(5, 1, 1))

    # A shared room belongs to the earlier node until its fight is cleared, then to the later one.
    def test_effective_node(self):
        self.assertEqual(self.exits._resolve_effective_node("ch1", 10, 3), 4)
        self.fight._cleared_rooms.add((10, 3))
        self.assertEqual(self.exits._resolve_effective_node("ch1", 10, 3), 5)
        self.assertIsNone(self.exits._resolve_effective_node("ch1", None, 3))
        self.assertIsNone(self.exits._resolve_effective_node("ch3", 10, 3))

    # The current node only moves forward, and the gate's run state follows.
    def test_advance_node(self):
        self.fight.current_room_num = 5
        self.exits._maybe_advance_node("ch1")
        self.assertEqual(self.fight._ch1_node_id, 5)
        self.assertEqual(self.fight.audited, [("node", {"node_id": 5, "event": "transition"})])
        self.fight.gate.moves.move_to.assert_called_once_with(5, scope="ch1")
        self.fight.current_room_num = 1
        self.exits._maybe_advance_node("ch1")
        self.assertEqual(self.fight._ch1_node_id, 5)

    # Chapter 2 only moves on to a higher node and then marks the continue as not yet seen.
    def test_advance_chapter2(self):
        self.fight._ch2_node_id = 19
        self.fight.current_floor_id, self.fight.current_room_num = 20, 1
        self.exits._maybe_advance_node("ch2")
        self.assertEqual(self.fight._ch2_node_id, 20)
        self.assertFalse(self.fight._node_continue_seen)

    # A continued run gets its recovery variables only while the entry is recent, and its start position once per scene.
    def test_continue(self):
        self.assertIsNone(self.exits._node_continue_recovery_vars())
        self.assertIsNone(self.exits._node_continue_born_pos_override())
        self.fight._run_is_genuine_continue = True
        self.assertEqual(self.exits._node_continue_recovery_vars(), {"v": 1})
        self.fight._fresh_entry_ts = 1.0
        self.assertIsNone(self.exits._node_continue_recovery_vars())
        self.assertEqual(self.exits._node_continue_born_pos_override(), (1, 2))
        self.fight._born_pos_override_applied_slids.add("S")
        self.assertIsNone(self.exits._node_continue_born_pos_override())

    # A chapter 1 exit saves the node, unlocks the next one and pushes the settle screen, once per session.
    def test_chapter1_exit(self):
        exit_ = {"node_id": 4, "tag": "a"}
        self.exits._handle_node_exit_bookkeeping(exit_)
        STATE.mark_room_cleared.assert_called_once_with("a", 10, 1)
        STATE.mark_node_finished.assert_called_once_with("a", 4)
        self.fight.gate.story_nodes.grant_rewards.assert_called_once_with(4, True)
        self.fight.gate.story_nodes.push_unlock.assert_called_once_with({"nodes": [{"node_id": 4, "state": 1}, {"node_id": 5, "state": 2}]})
        self.fight.gate.story_nodes.push_save.assert_called_once_with({"node_id": 4, "result_list": [], "max_node_id": 4})
        STATE.clear_pending_settle.assert_called_once_with("a", "ch1")
        self.exits._handle_node_exit_bookkeeping(exit_)
        self.fight.gate.story_nodes.push_save.assert_called_once()

    # With a story playing the screen waits, and what is saved is marked pending.
    def test_chapter1_exit_waits_for_story(self):
        self.fight._story_active = True
        self.exits._handle_node_exit_bookkeeping({"node_id": 4, "tag": "a"})
        self.fight.gate.story_nodes.push_save.assert_not_called()
        STATE.set_pending_settle.assert_called_once_with("a", "ch1", 4, "a")
        self.assertEqual(self.fight._pending_node_exit, {"node_id": 4, "tag": "a"})

    # A finished node before the run's start is only walked through.
    def test_chapter1_exit_backtrack(self):
        STATE.get_finished_node_ids.return_value = [4]
        self.fight._run_start_ci = 1
        self.exits._handle_node_exit_bookkeeping({"node_id": 4, "tag": "a"})
        STATE.mark_node_finished.assert_not_called()
        self.assertEqual(self.fight._node_save_pushed_this_session, set())

    # A node followed by gap nodes also quits the scene and leaves the stage.
    def test_gap_nodes_leave(self):
        self.exits._do_node_exit_settle_push({"node_id": 5, "tag": "b"})
        self.assertEqual(self.fight.first("gs2c_call_scene")["method"], "quit_scene")
        self.fight.gate.progress.leave.assert_called_once()

    # A transition's settle goes to the chapter of the node it crosses, and a crossing without a node settles nothing.
    def test_transition_dispatch(self):
        self.exits.handle_tp_next_room_before(1, 3, 2)
        self.assertEqual(STATE.mark_node_finished.call_args.args, ("a", 4))
        self.fight._tp_settle_hint = {"room_num": 3, "tp_dir": 2, "floor_id": 10}
        self.exits.handle_tp_next_room_before(1, 7, 7)
        self.assertIsNone(self.fight._tp_settle_hint)
        self.fight.ss = mock.Mock()
        self.exits.handle_tp_next_room_before(1, 3, 2)
        self.fight.ss.on_tp_before.assert_called_once_with(1, 3, 2)

    # A chapter 2 exit for another node than the one played is a shared boundary: it opens the exits and saves nothing.
    def test_chapter2_foreign_exit(self):
        self.fight._ch2_node_id = 21
        self.fight.current_floor_id, self.fight.current_room_num = 20, 1
        self.exits._handle_ch2_node_exit({"node_id": 22, "tag": "x"})
        self.assertEqual(self.fight._node_save_pushed_this_session, set())
        self.assertTrue(self.fight.fight_end_seen)
        self.assertEqual(self.fight.pushed_rooms, [("pass", 1), "tp"])

    # A chapter 2 exit saves the node, unlocks its successor and gap nodes, and moves the session on.
    def test_chapter2_exit(self):
        self.fight._ch2_node_id = 20
        self.fight.current_floor_id, self.fight.current_room_num = 20, 1
        self.exits._handle_ch2_node_exit({"node_id": 20, "tag": "c"})
        self.fight.gate.story_nodes.push_save.assert_called_once_with({"node_id": 20, "result_list": [], "max_node_id": 20})
        self.fight.gate.story_nodes.push_unlock.assert_called_once_with({"nodes": [{"node_id": 20, "state": 1}, {"node_id": 21, "state": 2}]})
        STATE.clear_pending_settle.assert_called_once_with("a", "ch2")

    # A chapter 2 premature finish room is cleared by its settling crossing.
    def test_chapter2_premature_finish(self):
        self.fight._ch2_node_id = 20
        self.fight.current_floor_id, self.fight.current_room_num = 20, 2
        self.exits._handle_ch2_node_exit({"node_id": 20, "tag": "c"})
        self.assertIn((20, 2), self.fight._cleared_rooms)
        self.assertTrue(self.fight.fight_end_seen)
        self.assertEqual(self.fight.pushed_rooms[:2], ["walls", ("pass", 1)])

    # The successor of a finished session node is adopted as the session node and settled.
    def test_chapter2_forward_successor_adopted(self):
        self.fight._ch2_node_id = 20
        self.fight._cleared_rooms = {(20, 2)}
        self.fight.current_floor_id, self.fight.current_room_num = 20, 1
        with mock.patch.object(self.exits, "_do_ch2_node_exit_bookkeeping") as bookkeeping:
            self.exits._handle_ch2_node_exit({"node_id": 21, "tag": "n"})
        self.assertEqual(self.fight._ch2_node_id, 21)
        self.assertFalse(self.fight._node_continue_seen)
        self.assertIn(("node", {"node_id": 21, "event": "transition"}), self.fight.audited)
        bookkeeping.assert_called_once_with({"node_id": 21, "tag": "n"})
        self.assertTrue(any("forward successor of already-finished session node 20" in line for line in self.fight.lines()))

    # The unfinished predecessor of the session node is settled as it is, and a finished one only opens the boundary room.
    def test_chapter2_predecessor(self):
        self.fight._ch2_node_id = 21
        self.fight.current_floor_id, self.fight.current_room_num = 20, 1
        with mock.patch.object(self.exits, "_do_ch2_node_exit_bookkeeping") as bookkeeping:
            self.exits._handle_ch2_node_exit({"node_id": 20, "tag": "p"})
        bookkeeping.assert_called_once_with({"node_id": 20, "tag": "p"})
        self.assertEqual(self.fight._ch2_node_id, 21)
        self.assertTrue(any("unfinished predecessor of session node 21" in line for line in self.fight.lines()))
        self.fight._node_save_pushed_this_session.clear()
        self.fight._cleared_rooms = {(20, 2)}
        with mock.patch.object(self.exits, "_do_ch2_node_exit_bookkeeping") as bookkeeping:
            self.exits._handle_ch2_node_exit({"node_id": 20, "tag": "p"})
        bookkeeping.assert_not_called()
        self.assertTrue(any("ignoring exit for node 20 (p)" in line for line in self.fight.lines()))

    # A boundary room that already ended its fight is not opened again.
    def test_chapter2_boundary_room_opened_once(self):
        self.fight._ch2_node_id = 21
        self.fight.fight_end_seen = True
        self.fight.current_floor_id, self.fight.current_room_num = 20, 1
        self.fight._cleared_rooms = {(20, 2)}
        self.exits._handle_ch2_node_exit({"node_id": 20, "tag": "p"})
        self.assertEqual(self.fight.pushed_rooms, [])
        self.assertNotIn((20, 1), self.fight._cleared_rooms)

    # A second exit of a node already saved this session is logged and does nothing more.
    def test_chapter2_exit_repeated(self):
        self.fight._ch2_node_id = 20
        self.fight.current_floor_id, self.fight.current_room_num = 20, 1
        self.fight._node_save_pushed_this_session = {20}
        self.exits._handle_ch2_node_exit({"node_id": 20, "tag": "c"})
        self.fight.gate.story_nodes.push_save.assert_not_called()
        self.assertTrue(any("already pushed this session, not re-triggering" in line for line in self.fight.lines()))

    # An exit during a story is held back and saved as a pending settle until the story ends.
    def test_chapter2_exit_deferred_by_story(self):
        self.fight._ch2_node_id = 20
        self.fight.current_floor_id, self.fight.current_room_num = 20, 1
        self.fight._story_active = True
        self.fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS = 30
        self.exits._handle_ch2_node_exit({"node_id": 20, "tag": "c"})
        self.assertEqual(self.fight._pending_node_exit, {"node_id": 20, "tag": "c", "ch2": True})
        self.assertIsNotNone(self.fight._pending_node_exit_defer_started)
        STATE.set_pending_settle.assert_called_once_with("a", "ch2", 20, "c")
        self.fight.gate.story_nodes.push_save.assert_not_called()
        self.assertEqual(self.fight._node_save_pushed_this_session, {20})

    # The chapter 3 block only applies on a morph floor where the node shares its first room with the one before.
    def test_chapter3_backward_block(self):
        self.exits._set_ch3_backward_tp_block(31)
        self.assertEqual(self.fight._ch3_no_backward_tp, ((30, 2), 302))
        self.exits._set_ch3_backward_tp_block(30)
        self.assertIsNone(self.fight._ch3_no_backward_tp)

    # Chapter 3 walks on to the next node when its first room is entered and the session node is finished.
    def test_chapter3_advance(self):
        self.fight._ch3_node_id = 30
        self.fight.current_floor_id, self.fight.current_room_num = 30, 2
        CH1.MAP_CONNECT = {30: {2: {"logic_num": 302}}}
        self.exits._maybe_advance_ch3_node()
        self.assertEqual(self.fight._ch3_node_id, 30)
        STATE.get_finished_node_ids.return_value = [30]
        self.exits._maybe_advance_ch3_node()
        self.assertEqual(self.fight._ch3_node_id, 31)
        self.assertEqual(self.fight._ch3_no_backward_tp, ((30, 2), 302))

    # A chapter 3 exit for the successor of a finished session node adopts it, saves it and refreshes the journey events.
    def test_chapter3_exit(self):
        self.fight._ch3_node_id = 30
        STATE.get_finished_node_ids.return_value = [30]
        self.exits._handle_ch3_node_exit({"node_id": 31, "tag": "e"})
        self.assertEqual(self.fight._ch3_node_id, 31)
        self.fight.gate.journey_events.refresh.assert_called_once()
        self.fight.gate.story_nodes.push_save.assert_called_once_with({"node_id": 31, "result_list": [], "max_node_id": 31})
        self.fight.gate.progress.leave.assert_called_once()

    # A chapter 3 exit during a story waits, and a foreign shared boundary exit only opens its room's exits.
    def test_chapter3_waits_and_foreign(self):
        self.fight._ch3_node_id = 30
        self.fight._story_active = True
        self.exits._handle_ch3_node_exit({"node_id": 30, "tag": "d"})
        self.assertEqual(self.fight._pending_node_exit, {"node_id": 30, "tag": "d", "ch3": True})
        self.fight._story_active = False
        self.fight._node_save_pushed_this_session.clear()
        self.exits._handle_ch3_node_exit({"node_id": 99, "tag": "z"})
        self.assertEqual(self.fight.pushed_rooms, [("pass", 1), "tp"])
        self.assertEqual(self.fight._node_save_pushed_this_session, set())

    # The unfinished predecessor of the session node is settled as it is, and a finished one is ignored with nothing opened.
    def test_chapter3_predecessor(self):
        self.fight._ch3_node_id = 31
        self.fight.current_floor_id, self.fight.current_room_num = 30, 1
        STATE.get_finished_node_ids.return_value = []
        with mock.patch.object(self.exits, "_do_ch3_node_exit_bookkeeping") as bookkeeping:
            self.exits._handle_ch3_node_exit({"node_id": 30, "tag": "p"})
        bookkeeping.assert_called_once_with({"node_id": 30, "tag": "p"})
        self.assertEqual(self.fight._ch3_node_id, 31)
        self.assertTrue(any("unfinished predecessor of session node 31" in line for line in self.fight.lines()))
        self.fight._node_save_pushed_this_session.clear()
        STATE.get_finished_node_ids.return_value = [30]
        with mock.patch.object(self.exits, "_do_ch3_node_exit_bookkeeping") as bookkeeping:
            self.exits._handle_ch3_node_exit({"node_id": 30, "tag": "p"})
        bookkeeping.assert_not_called()
        self.assertEqual(self.fight.pushed_rooms, [])
        self.assertFalse(self.fight.fight_end_seen)

    # A shared boundary room during a story waits for the story to end, and one whose fight ended opens nothing again.
    def test_chapter3_boundary_room_defers_and_repeats(self):
        self.fight._ch3_node_id = 30
        self.fight.current_floor_id, self.fight.current_room_num = 30, 1
        self.fight._story_active = True
        self.fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS = 30
        self.exits._handle_ch3_node_exit({"node_id": 99, "tag": "z"})
        self.assertEqual(self.fight._pending_ch3_shared_boundary_room, (30, 1))
        self.assertIsNotNone(self.fight._pending_ch3_shared_boundary_defer_started)
        self.assertEqual(self.fight.pushed_rooms, [])
        self.assertTrue(any("a story is active, deferring room_pass_status/TP creation until on_story_end" in line
                            for line in self.fight.lines()))
        self.fight._story_active = False
        self.fight.fight_end_seen = True
        self.exits._handle_ch3_node_exit({"node_id": 99, "tag": "z"})
        self.assertEqual(self.fight.pushed_rooms, [])
        self.assertNotIn((30, 1), self.fight._cleared_rooms)

    # Without an account the successor of the session node is not adopted.
    # A node already saved this session is not saved again.
    def test_chapter3_without_account_and_repeated(self):
        self.fight._ch3_node_id = 30
        self.fight.account_id = None
        self.exits._handle_ch3_node_exit({"node_id": 31, "tag": "e"})
        self.assertEqual(self.fight._ch3_node_id, 30)
        self.assertTrue(any("ignoring exit for node 31 (e)" in line for line in self.fight.lines()))
        self.fight._node_save_pushed_this_session = {30}
        self.exits._handle_ch3_node_exit({"node_id": 30, "tag": "d"})
        self.assertTrue(any("ch3 node-exit for node 30 (d) -- already pushed this session, not re-triggering" in line
                            for line in self.fight.lines()))

    # A room that ends an earlier node is a settle retry only on a fresh entry in a scene with settle areas.
    def test_shared_boundary_retry(self):
        self.assertFalse(self.exits._is_shared_boundary_settle_retry())
        self.fight._fresh_node_entry = True
        self.fight.current_room_num = 3
        self.fight._ch1_node_id = 5
        self.assertTrue(self.exits._is_shared_boundary_settle_retry())
        self.fight.scene = "none"
        self.assertFalse(self.exits._is_shared_boundary_settle_retry())


if __name__ == "__main__":
    unittest.main()
