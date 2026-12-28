# Tests of the heartbeat and the NPC interaction of a fight (features/fight_connection/fight_heartbeat and fight_interact).

import types
import unittest
from unittest import mock

import support

# The made-up chapter 3 data: node 4 is followed by a gap that leads to the menu.
CH3 = support.stub("features.story_data.chapter3", STORY=types.SimpleNamespace(gap_after={4: True}))
# The made-up stage kinds: stage 13 is an independent stage that is a minesweeper battle.
ROUTES = support.stub("features.story_data.routes", INDEPENDENT={13: {"minesweeper_battle": True}, 14: {}})
# The made-up chapter node settlements: crossing door 1 of room 2 on floor 100 settles node 8 of chapter 2.
NODES = support.stub("features.chapter_nodes.data", NODE_SETTLE_ON_TP={(100, 2, 1): {"chapter": "ch2", "node_id": 8, "tag": "t"}})
# The made-up test rig, which gives a fixed combo energy for the minesweeper battle.
RIG = support.stub("test_rig", minesweeper_combo_energy=lambda: 77)
# The made-up combo push channel, whose current push is number 3 with amount 40.
COMBO = support.stub("combo_push", current=lambda: (3, 40))
# The made-up room data: using an NPC is finish condition 6, and NPC 9 of room 2 on floor 100 is gated by variable "gate".
ROOMS = support.stub("features.fight_rooms.data", FINISH_USE_NPC=6, GATED_NPCS={(100, 2, 9): "gate"})
# The made-up room script settings: the right answer of riddle NPC 5 is option 2.
SETTINGS = support.stub("features.room_scripts.data", RIDDLE_ANSWERS={5: 2})
# The made-up kinds of events.
KINDS = support.stub("features.room_scripts.kinds", Event=types.SimpleNamespace(FINISH_INTERACT_NPC=8))
# The made-up Tome data: stage 23 is a Tome stage.
TOME = support.stub("features.tome_of_fate.data", STAGES={23: {}})
# What the real modules are replaced with.
STUBS = {
    "features.story_data.chapter3": CH3, "features.story_data.routes": ROUTES, "features.chapter_nodes.data": NODES, "test_rig": RIG,
    "combo_push": COMBO, "features.fight_rooms.data": ROOMS, "features.room_scripts.data": SETTINGS, "features.room_scripts.kinds": KINDS,
    "features.tome_of_fate.data": TOME, "core.seri": support.stub("core.seri", pack=lambda *args: args, unpack=lambda value: value),
}
# The modules of the two classes, which are forgotten around the import.
MODULES = ["features.fight_connection.fight_heartbeat", "features.room_scripts.fight_interact"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_heartbeat = support.import_with("features.fight_connection.fight_heartbeat", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session holding the clocks, the waiting pushes and the features the heartbeat reaches.
class FakeFight(support.RecordingPlayer):
    BATTLE_TASK_DEFER_SECONDS = 20    # how long the battle task waits for guides
    NODE_EXIT_STORY_MAX_WAIT_SECONDS = 180.0    # how long a node exit waits for a story

    # Starts on floor 100, room 2 of stage 99 with nothing waiting.
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 100    # the floor
        self.current_room_num = 2    # the room
        self.current_point_id = 99    # the stage
        self.replies = []    # the answers sent
        self.audited = []    # the audit events
        self.machine = None    # the side story machine
        self.gate = None    # the gate session
        self.fight_end_seen = False    # whether the fight ended
        self.wave_kill_count = 0    # the waves cleared
        self._cleared_rooms = set()    # the rooms cleared
        self._train = {"dirty": True}    # the training room tally
        self._appoint_rejoin_wait = None    # the rejoin held back
        self._god_npc_synced = True    # whether the God unit is in the scene
        self._rig_combo_due_at = None    # when the rig combo is due
        self._rig_combo_pushed = False    # whether it was pushed
        self.battle_task_pending = False    # whether the battle task waits
        self.battle_task_pending_since = None    # since when
        self._battle_task_pending_guide_ids = {8}    # the guides it waits for
        self._pending_node_exit = None    # the node exit held back
        self._pending_node_exit_defer_started = None    # when it was held
        self._pending_ch3_shared_boundary_room = None    # the chapter 3 room held back
        self._pending_ch3_shared_boundary_defer_started = None    # when it was held
        self._ch3_node_id = None    # the chapter 3 node
        self._tp_settle_hint = None    # the node the last door settles
        self._tp_points_to_reveal = []    # the doors to show
        self._air_wave_groups_to_close = []    # the air wall groups to close
        self._reversible_tl_pending = 0    # the timeline syncs left
        self._rerun_fm_at_hb = 0    # the beats before the modules rerun
        self._net_flip_at_hb = 0    # the beats before the net flips
        self._reversible_tl_post_pending = False    # whether the post sync waits
        self._resume_chain_ready_at = None    # when the post sync may run
        self._exhibition_npc_event_names = {}    # the exhibition NPC events
        self._exhibition_npc_oneshot = set()    # the one-shot ones
        self._exhibition_npc_fired = set()    # the ones that fired
        self._func_npc_drop_uuids = {}    # the drops of the NPCs not yet picked
        self._interacted_npc_ids = set()    # the NPCs talked to
        self.tower_sync_vars = {}    # the tower variables
        self.room_sync_vars = {}    # the room variables
        self.training = mock.Mock()    # the training room
        self.squad = mock.Mock()    # the squad
        self.combat = mock.Mock()    # the hero combat
        self.node_exits = mock.Mock()    # the node exits
        self.transitions = mock.Mock()    # the room transitions
        self.task_banner = mock.Mock()    # the battle task banner
        self.scene_sync = mock.Mock()    # the scene sync
        self.scene_sync._func_npc_end_module.return_value = None
        self.scene_sync._is_repeatable_func_npc.return_value = False
        self.scene_state = mock.Mock()    # the scene state
        self.scene_state._interact_would_do_something.return_value = True
        self.tome = types.SimpleNamespace(
            _ult_refresh_due_at=None, _curse_recast_due_at=None, _curse_refresh_ultimate=mock.Mock(), _curse_recast_magics=mock.Mock(),
            _curse_recast_pending=False)    # the Tome state

    # The gate session, if any.
    def _gate_session(self):
        return self.gate

    # The stage machine, which is this made-up session itself, as it answers the calls.
    @property
    def stage_machine(self):
        return self

    # The side story machine.
    def _ss_machine(self):
        return self.machine

    # Records an answer.
    def send_reply(self, name, session_id, body, proto_id):
        self.replies.append((name, session_id, body, proto_id))

    # The run audit, which is this made-up session itself, as it records the audit calls.
    @property
    def run_audit(self):
        return self

    # Records an audit event.
    def _audit(self, kind, data=None):
        self.audited.append((kind, data))

    # Records a fired scene event.
    def _audit_event_fired(self, kind, **keywords):
        self.audited.append(("fired", kind, keywords))


# A made-up request as the router hands it over.
def request(**body):
    return types.SimpleNamespace(name="c2gs_x", proto_id=7, session_id=5, body=body)


# The heartbeat's behaviour.
class HeartbeatTest(unittest.TestCase):
    # Starts the heartbeat on a fresh fight.
    def setUp(self):
        self.fight = FakeFight()
        self.beat = fight_heartbeat.Heartbeat(self.fight)

    # A beat answers the game and flushes the training tally; a beat with nothing due does nothing else.
    def test_beat_answers(self):
        self.beat._on_heartbeat_fs(request())
        self.assertEqual(self.fight.replies, [("c2gs_heartbeat_fs", 5, {"errcode": 0, "server_rproto_recv_num": 0}, 7)])
        self.fight.training._train_flush.assert_called_once_with(force=True)
        self.assertEqual(self.fight.events, [])
        self.assertIsNone(self.beat._on_heartbeat_fs_ack(request()))

    # A rejoin that has waited over a second is released.
    def test_appoint_rejoin(self):
        self.fight._appoint_rejoin_wait = {"since": 10.0}
        with mock.patch("time.time", return_value=10.5):
            self.beat._on_heartbeat_fs(request())
        self.fight.squad._flush_appoint_rejoin.assert_not_called()
        with mock.patch("time.time", return_value=12.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.squad._flush_appoint_rejoin.assert_called_once()

    # The Tome timers fire when they are due: the ultimate refresh, and the deferred re-cast once.
    def test_tome_timers(self):
        self.fight.tome._ult_refresh_due_at = 5.0
        self.fight.tome._curse_recast_due_at = 5.0
        with mock.patch("time.time", return_value=4.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.tome._curse_refresh_ultimate.assert_not_called()
        with mock.patch("time.time", return_value=6.0):
            self.beat._on_heartbeat_fs(request())
            self.beat._on_heartbeat_fs(request())
        self.assertEqual(self.fight.tome._curse_refresh_ultimate.call_count, 2)
        self.fight.tome._curse_recast_magics.assert_called_once_with()
        self.assertIsNone(self.fight.tome._curse_recast_due_at)

    # A new rig combo push is sent once the God unit is in the scene, and remembered.
    def test_combo_push(self):
        self.beat._combo_push_seen = 3
        self.beat._on_heartbeat_fs(request())
        self.fight.combat._rig_push_combo_amount.assert_not_called()
        self.beat._combo_push_seen = 2
        self.fight._god_npc_synced = False
        self.beat._on_heartbeat_fs(request())
        self.fight.combat._rig_push_combo_amount.assert_not_called()
        self.fight._god_npc_synced = True
        self.beat._on_heartbeat_fs(request())
        self.beat._on_heartbeat_fs(request())
        self.fight.combat._rig_push_combo_amount.assert_called_once_with(40)

    # The rig's combo energy is sent once its delay is over: the minesweeper battle's amount, or the plain energy.
    def test_rig_combo(self):
        self.beat._combo_push_seen = 3
        self.fight._rig_combo_due_at = 5.0
        with mock.patch("time.time", return_value=6.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.combat._rig_push_combo_energy.assert_called_once_with()
        self.assertTrue(self.fight._rig_combo_pushed)
        self.fight._rig_combo_due_at = 5.0
        self.fight.current_point_id = 13
        with mock.patch("time.time", return_value=6.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.combat._rig_push_combo_amount.assert_called_once_with(77)

    # The battle task that waited for a guide is pushed when the safety wait is over, not before.
    def test_battle_task_safety_net(self):
        self.fight.battle_task_pending = True
        self.fight.battle_task_pending_since = 100.0
        with mock.patch("time.time", return_value=110.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.task_banner._push_battle_task.assert_not_called()
        with mock.patch("time.time", return_value=121.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.task_banner._push_battle_task.assert_called_once_with()
        self.assertEqual((self.fight.battle_task_pending, self.fight._battle_task_pending_guide_ids), (False, set()))

    # A node exit that waited for a story is released after the longest wait, by the kind of node it is.
    def test_node_exit_defer(self):
        for kind, method in (("ch2", "_do_ch2_node_exit_bookkeeping"), ("ch3", "_do_ch3_node_exit_bookkeeping"), (None, "_do_node_exit_settle_push")):
            self.fight._pending_node_exit = {"node_id": 3, "tag": "t", **({kind: True} if kind else {})}
            self.fight._pending_node_exit_defer_started = 100.0
            with mock.patch("time.time", return_value=150.0):
                self.beat._on_heartbeat_fs(request())
            self.assertIsNotNone(self.fight._pending_node_exit)
            with mock.patch("time.time", return_value=300.0):
                self.beat._on_heartbeat_fs(request())
            getattr(self.fight.node_exits, method).assert_called_once()
            self.assertIsNone(self.fight._pending_node_exit)
        self.fight._pending_node_exit = {"node_id": 3, "tag": "t", "sc": True}
        self.fight._pending_node_exit_defer_started = 0.0
        self.fight.machine = mock.Mock()
        with mock.patch("time.time", return_value=300.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.machine.do_node_exit.assert_called_once()

    # A chapter 3 room held for a story is passed after the longest wait, with doors unless the node leaves to the menu.
    def test_shared_boundary(self):
        self.fight._pending_ch3_shared_boundary_room = (100, 5)
        self.fight._pending_ch3_shared_boundary_defer_started = 100.0
        with mock.patch("time.time", return_value=150.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.transitions._push_room_pass_status.assert_not_called()
        with mock.patch("time.time", return_value=300.0):
            self.beat._on_heartbeat_fs(request())
        self.assertEqual(self.fight._cleared_rooms, {(100, 5)})
        self.fight.transitions._push_room_pass_status.assert_called_once_with(1)
        self.fight.transitions._push_create_room_tp_points.assert_called_once_with()
        self.fight._pending_ch3_shared_boundary_room = (100, 6)
        self.fight._pending_ch3_shared_boundary_defer_started = 100.0
        self.fight._ch3_node_id = 4
        with mock.patch("time.time", return_value=300.0):
            self.beat._on_heartbeat_fs(request())
        self.assertEqual(self.fight.transitions._push_create_room_tp_points.call_count, 1)

    # A door's node that neither usual way settled is settled by the heartbeat after the grace period.
    def test_settle_hint(self):
        self.fight._tp_settle_hint = {"floor_id": 100, "room_num": 2, "tp_dir": 1, "ts": 100.0}
        with mock.patch("time.time", return_value=102.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.node_exits._handle_ch2_node_exit.assert_not_called()
        with mock.patch("time.time", return_value=105.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.node_exits._handle_ch2_node_exit.assert_called_once()
        self.assertIsNone(self.fight._tp_settle_hint)

    # Doors waiting to be shown and air walls waiting to be closed are sent once.
    def test_reveal_and_close(self):
        self.fight._tp_points_to_reveal = [1, 3]
        self.fight._air_wave_groups_to_close = [7]
        self.beat._on_heartbeat_fs(request())
        self.beat._on_heartbeat_fs(request())
        self.assertEqual([call.args for call in self.fight.transitions._push_show_tp_point_effect.call_args_list], [(1,), (3,)])
        self.fight.scene_state._push_close_air_wave_group.assert_called_once_with(7)
        self.assertEqual((self.fight._tp_points_to_reveal, self.fight._air_wave_groups_to_close), ([], []))

    # The deferred scene syncs run once their beat counts run out, and the post sync waits for its time.
    def test_scene_syncs(self):
        self.fight._reversible_tl_pending = 2
        self.fight._rerun_fm_at_hb = 2
        self.fight._net_flip_at_hb = 1
        self.fight._reversible_tl_post_pending = True
        self.fight._resume_chain_ready_at = 50.0
        with mock.patch("time.time", return_value=40.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.scene_sync._push_net_reversible_flips.assert_called_once_with()
        self.fight.scene_sync._push_rerun_func_modules.assert_not_called()
        self.fight.scene_sync._push_sync_reversible_timelines.assert_called_once_with()
        with mock.patch("time.time", return_value=60.0):
            self.beat._on_heartbeat_fs(request())
        self.fight.scene_sync._push_rerun_func_modules.assert_called_once_with()
        self.fight.scene_sync._push_sync_reversible_timelines.assert_called_with(post=True)
        self.assertFalse(self.fight._reversible_tl_post_pending)


# The NPC interaction's behaviour.
class InteractTest(unittest.TestCase):
    # Starts the heartbeat, which also answers the interaction, on a fresh fight.
    def setUp(self):
        self.fight = FakeFight()
        self.beat = fight_heartbeat.Heartbeat(self.fight)

    # Builds the interaction request of NPC `npc_id`, with the `args` the player chose.
    def talk(self, npc_id, *args):
        return request(id=npc_id, pack_args=list(args))

    # Talking to an ordinary NPC is answered, meets the finish condition, and marks the NPC as talked to and audited.
    def test_ordinary_npc(self):
        self.beat._on_interact_with_npc(self.talk(7))
        self.assertEqual(self.fight.replies, [("c2gs_interact_with_npc", 5, {"errcode": 0}, 7)])
        self.fight.scene_state._finish_event.assert_called_once_with(6, 7)
        self.fight.scene_sync._push_update_functional_npc_interaction_status.assert_called_once_with(7, True)
        self.assertEqual(self.fight._interacted_npc_ids, {(100, 2, 7)})
        self.assertEqual([entry[0] for entry in self.fight.audited], ["npc_interact", "fired"])

    # An NPC that does nothing yet, or that a variable gates, is not marked; a repeatable one is audited but not marked.
    def test_npc_that_does_nothing(self):
        self.fight.scene_state._interact_would_do_something.return_value = False
        self.beat._on_interact_with_npc(self.talk(7))
        self.assertEqual(self.fight._interacted_npc_ids, set())
        self.fight.scene_state._interact_would_do_something.return_value = True
        self.beat._on_interact_with_npc(self.talk(9))
        self.assertEqual(self.fight._interacted_npc_ids, set())
        self.fight.room_sync_vars = {(100, 2): {"gate": True}}
        self.beat._on_interact_with_npc(self.talk(9))
        self.assertEqual(self.fight._interacted_npc_ids, {(100, 2, 9)})
        self.fight.scene_sync._is_repeatable_func_npc.return_value = True
        self.beat._on_interact_with_npc(self.talk(8))
        self.assertNotIn((100, 2, 8), self.fight._interacted_npc_ids)
        self.assertEqual(self.fight.audited[-2][0], "npc_interact")

    # A second press on an ordinary NPC already talked to is ignored with no answer; it is not audited or marked again.
    def test_repeat_press_ignored(self):
        self.beat._on_interact_with_npc(self.talk(7))
        self.assertIsNone(self.beat._on_interact_with_npc(self.talk(7)))
        self.assertEqual(len(self.fight.replies), 1)
        self.fight.scene_state._finish_event.assert_called_once_with(6, 7)
        self.fight.scene_sync._push_update_functional_npc_interaction_status.assert_called_once_with(7, True)
        self.assertEqual([entry[0] for entry in self.fight.audited], ["npc_interact", "fired"])

    # A press with something chosen, and a chain, exhibition or repeatable NPC, are answered every time.
    def test_repeat_press_exceptions(self):
        self.fight._interacted_npc_ids = {(100, 2, 7), (100, 2, 5), (100, 2, 4), (100, 2, 8)}
        self.beat._on_interact_with_npc(self.talk(7, {"action": 2, "uuid": 3}))
        self.assertEqual(len(self.fight.replies), 1)
        self.fight.scene_sync._func_npc_end_module.return_value = "end"
        self.fight.scene_sync._func_npc_post_module.return_value = None
        self.fight.scene_sync._func_npc_terminal_chest.return_value = None
        self.beat._on_interact_with_npc(self.talk(5))
        self.fight.scene_sync._func_npc_end_module.return_value = None
        self.fight._exhibition_npc_event_names = {4: "ev"}
        self.beat._on_interact_with_npc(self.talk(4))
        self.fight.scene_sync._is_repeatable_func_npc.return_value = True
        self.beat._on_interact_with_npc(self.talk(8))
        self.assertEqual(len(self.fight.replies), 4)

    # The side story machine and the Tome lobby hear about the talk.
    def test_machine_and_tome(self):
        self.fight.machine = mock.Mock()
        self.fight.current_point_id = 23
        self.fight.current_room_num = 0
        self.fight.gate = mock.Mock()
        self.beat._on_interact_with_npc(self.talk(7, {"x": 1}))
        self.fight.machine.on_npc_interact.assert_called_once_with(7, [{"x": 1}])
        self.fight.gate.tome_run.maybe_offer_segments.assert_called_once_with()

    # A lobby NPC of the Tome stage casts the restored magics at once when one was pending.
    def test_tome_recast(self):
        self.fight.current_point_id = 23
        self.fight.tome._curse_recast_pending = True
        self.fight.tome._curse_recast_due_at = 90.0
        self.beat._on_interact_with_npc(self.talk(7))
        self.fight.tome._curse_refresh_ultimate.assert_called_once_with()
        self.fight.tome._curse_recast_magics.assert_called_once_with()
        self.assertIsNone(self.fight.tome._curse_recast_due_at)

    # An exhibition NPC runs its event, and one that is removed after use is removed once.
    def test_exhibition_npc(self):
        self.fight._exhibition_npc_event_names = {4: "ev"}
        self.fight._exhibition_npc_oneshot = {4}
        self.beat._on_interact_with_npc(self.talk(4))
        self.beat._on_interact_with_npc(self.talk(4))
        self.assertEqual(self.fight.scene_sync._push_run_func_module.call_count, 2)
        self.fight.scene_sync._push_remove_functional_npc.assert_called_once_with(4)
        self.assertEqual(self.fight._interacted_npc_ids, set())

    # A riddle NPC with a wrong answer stays; the right answer removes it, runs its module and gives the quiz's chest.
    def test_riddle_npc(self):
        self.fight.scene_sync._func_npc_end_module.return_value = "end"
        self.fight.scene_sync._func_npc_post_module.return_value = "post"
        self.fight.scene_sync._func_npc_terminal_chest.return_value = {"prop_npc_id": 6, "chest_id": 3, "pos_key": None}
        self.beat._on_interact_with_npc(self.talk(5, {"option_index": 1}))
        self.fight.scene_sync._push_remove_functional_npc.assert_not_called()
        self.beat._on_interact_with_npc(self.talk(5, {"option_index": 2}))
        self.fight.scene_sync._push_remove_functional_npc.assert_any_call(5)
        self.fight.scene_sync._push_remove_functional_npc.assert_any_call(6)
        self.assertEqual([call.args[0] for call in self.fight.scene_sync._push_run_func_module.call_args_list], ["end", "post"])
        self.fight.scene_sync._push_guide_chest.assert_called_once_with(3, "NPC1")
        self.assertEqual(self.fight._interacted_npc_ids, set())

    # A riddle NPC with no answer picked, and a chain NPC with no later module or chest, still run the end module once.
    def test_chain_npc_without_answer_or_extras(self):
        self.fight.scene_sync._func_npc_end_module.return_value = "end"
        self.fight.scene_sync._func_npc_post_module.return_value = None
        self.fight.scene_sync._func_npc_terminal_chest.return_value = None
        self.beat._on_interact_with_npc(self.talk(5))
        self.fight.scene_sync._push_run_func_module.assert_called_once_with("end")
        self.fight.scene_sync._push_guide_chest.assert_not_called()
        self.assertTrue(any("correct answer (picked None, correct 2)" in line for line in self.fight.lines()))

    # A quiz chest without a standing giver is given at the position NPC1 unless it names one, and removes no extra NPC.
    def test_quiz_chest_without_giver(self):
        self.fight.scene_sync._func_npc_end_module.return_value = "end"
        self.fight.scene_sync._func_npc_post_module.return_value = None
        self.fight.scene_sync._func_npc_terminal_chest.return_value = {"chest_id": 3, "pos_key": "P"}
        self.beat._on_interact_with_npc(self.talk(7))
        self.fight.scene_sync._push_remove_functional_npc.assert_called_once_with(7)
        self.fight.scene_sync._push_guide_chest.assert_called_once_with(3, "P")

    # A failing magic re-cast is logged, and the lobby is not asked again.
    def test_tome_recast_failure(self):
        self.fight.current_point_id = 23
        self.fight.tome._curse_recast_pending = True
        self.fight.tome._curse_recast_magics.side_effect = RuntimeError("cast")
        self.beat._on_interact_with_npc(self.talk(7))
        self.assertFalse(self.fight.tome._curse_recast_pending)
        self.assertTrue(any("CURSE_RING magic re-cast failed: cast" in line for line in self.fight.lines()))
        self.assertTrue(any("CURSE_RING lobby NPC 7 interacted" in line for line in self.fight.lines()))

    # Outside a Tome stage a pending re-cast is left for later.
    def test_tome_recast_only_on_tome_stage(self):
        self.fight.current_point_id = 5
        self.fight.tome._curse_recast_pending = True
        self.beat._on_interact_with_npc(self.talk(7))
        self.assertTrue(self.fight.tome._curse_recast_pending)
        self.fight.tome._curse_recast_magics.assert_not_called()

    # Picking the last dropped item of an NPC asks the scene for the reward; earlier picks only count down.
    def test_pick_drop(self):
        self.fight._func_npc_drop_uuids = {(100, 2, 7): {1, 2}}
        self.beat._on_interact_with_npc(self.talk(7, {"action": 2, "uuid": 1}))
        self.assertNotIn("gs2c_call_scene", [kind for kind, detail in self.fight.events])
        self.beat._on_interact_with_npc(self.talk(7, {"action": 2, "uuid": 2}))
        self.assertEqual(self.fight.first("gs2c_call_scene")["method"], "on_pick_func_npc_all_reward")
        self.assertEqual(self.fight._func_npc_drop_uuids, {})


if __name__ == "__main__":
    unittest.main()
