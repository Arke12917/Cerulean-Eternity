# Tests of the door, squad, stage and node scene calls of a fight (features/fight_rooms/fight_scene_doors and its parts).

import types
import unittest
from unittest import mock

import support
from core.scene_router import STOP

# The made-up chapter 2 data: node 1 leads to node 2, and room 40 is one that must not finish early.
CH2 = support.stub("features.story_data.chapter2", STORY=types.SimpleNamespace(
    map_connect={1: {2: {"logic_num": 40}, 3: {"logic_num": 41}}}, next_main={1: 2}), PREMATURE_FINISH_ROOMS={40})
# The made-up chapter 3 data: node 5 leads to node 6.
CH3 = support.stub("features.story_data.chapter3", STORY=types.SimpleNamespace(next_main={5: 6}))
# The made-up room data: the kill-all finish condition and the room map, whose room 3 has a door 1 to room 4.
ROOMS = support.stub("features.fight_rooms.data", FINISH_KILL_ALL=3, MAP_CONNECT={1: {3: {"connections": {1: {"target_room_num": 4}}}}})
# The made-up scene index: scene "S" ends through door 1 and runs a module after its wave, and a room is gated by guide 8.
INDEX = support.stub("features.room_scripts.index", FIGHT_END_DOORS={"S": {1}}, POST_WAVE_MODULES={"S": ["mod"]}, GATING_GUIDES={9: (8,)})
# The made-up kinds of events.
KINDS = support.stub("features.room_scripts.kinds", Event=types.SimpleNamespace(FUNC_MODULE=6))
# The made-up storage, which records what is saved.
STORE = mock.Mock()
# What the real modules are replaced with.
STUBS = {
    "features.story_data.chapter2": CH2, "features.story_data.chapter3": CH3, "features.fight_rooms.data": ROOMS,
    "features.room_scripts.index": INDEX, "features.room_scripts.kinds": KINDS, "state_store": STORE,
    "core.seri": support.stub("core.seri", pack=lambda *args: args, unpack=lambda value: value),
}
# The modules of the four classes, which are forgotten around the import.
MODULES = ["features.fight_rooms.fight_scene_doors", "features.battle_team.fight_squad_calls", "features.fight_rooms.fight_stage_calls",
           "features.fight_rooms.fight_node_continue"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_scene_doors = support.import_with("features.fight_rooms.fight_scene_doors", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session holding the room, the squad and the state the scene calls keep.
class FakeFight(support.RecordingPlayer):
    BATTLE_EPISODE_BOX_STATE_OPEN_INTERACTIVE = 4    # the status of a chest that can be opened
    BATTLE_TASK_DEFER_SECONDS = 20    # how long the battle task waits for guides

    # Starts on floor 1, room 3 of a fight in scene "S" with nothing opened.
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 1    # the floor
        self.current_room_num = 3    # the room
        self.audited = []    # the audit events
        self.gate = None    # the gate session
        self.machine = None    # the side story machine
        self.room_sync_vars = {}    # the room variables
        self.fight_end_seen = False    # whether the fight ended
        self._cleared_rooms = set()    # the rooms cleared
        self.wave_kill_count = 0    # the waves cleared
        self._replay_wave_kills = {}    # the waves cleared per room
        self._ch2_node_id = None    # the chapter 2 node
        self._ch3_node_id = None    # the chapter 3 node
        self._left_slots = set()    # the slots whose hero left
        self._ch3_sub_hero_joined = set()    # the slots whose hero joined
        self._known_god_skill_level = 0    # the highest God skill level
        self._unlocked_boxes = set()    # the chests unlocked
        self._appoint_tp_dirs_opened = {}    # the doors opened by direction
        self._node_continue_seen = False    # whether a node continue was seen
        self._train = {"anom_logged": 0}    # the training room tally
        self._hero_uuid_to_buddy_id = {}    # the heroes by uuid
        self.battle_task_pending = False    # whether the battle task waits
        self.battle_task_pending_since = None    # since when
        self._battle_task_pending_guide_ids = set()    # the guides it waits for
        self.scene_state = mock.Mock(_current_scene_logic_id=lambda: "S")    # the scene state
        self.transitions = mock.Mock()    # the room transitions
        self.transitions._room_tp_gate_unmet.return_value = []
        self.transitions._room_expected_wave_kills.return_value = 2
        self.node_exits = mock.Mock()    # the node exits
        self.node_exits._is_shared_boundary_settle_retry.return_value = False
        self.scene_sync = mock.Mock()    # the scene sync
        self.squad = mock.Mock()    # the squad
        self.squad._sub_hero_cfg.return_value = None    # the squad reserves no scripted sub hero for the floor unless a test says so
        self.training = mock.Mock()    # the training room
        self.training._is_training_fight.return_value = True
        self.task_banner = mock.Mock()    # the battle task banner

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


# A made-up scene call: its method and the packed arguments, which `seri.unpack` returns as they are.
def call(method, *args):
    return types.SimpleNamespace(method=method, request=types.SimpleNamespace(body={"pack_args": list(args)}))


# The behaviour shared by the tests: a fresh fight and its scene actions.
class ActionsCase(unittest.TestCase):
    # Starts the scene actions on a fresh fight.
    def setUp(self):
        STORE.reset_mock()
        STORE.get_opened_box_ids.return_value = []
        STORE.get_finished_guide_ids.return_value = []
        self.fight = FakeFight()
        self.actions = fight_scene_doors.SceneActions(self.fight)


# The door scene calls.
class DoorsTest(ActionsCase):
    # The exit gate variables of the room are marked met and audited; a room without any changes nothing.
    def test_open_all_transmit(self):
        self.actions._scene_open_all_transmit(call("open_all_transmit"))
        self.assertEqual(self.fight.room_sync_vars, {})
        self.fight.transitions._room_tp_gate_unmet.return_value = ["v1", "v2"]
        self.actions._scene_open_all_transmit(call("open_all_transmit"))
        self.assertEqual(self.fight.room_sync_vars, {(1, 3): {"v1": True, "v2": True}})
        self.assertEqual([entry[0] for entry in self.fight.audited], ["scene_var", "scene_var"])
        self.actions._scene_open_all_transmit(call("other"))
        self.assertEqual(len(self.fight.audited), 2)

    # A retried shared-boundary settle treats the call as the room finishing, once.
    def test_open_all_transmit_retry(self):
        self.actions._scene_open_all_transmit_2(call("open_all_transmit"))
        self.fight.transitions._push_room_pass_status.assert_not_called()
        self.fight.node_exits._is_shared_boundary_settle_retry.return_value = True
        for _ in range(2):
            self.actions._scene_open_all_transmit_2(call("open_all_transmit"))
        self.assertTrue(self.fight.fight_end_seen)
        self.assertEqual(self.fight._cleared_rooms, {(1, 3)})
        self.fight.transitions._push_room_pass_status.assert_called_once_with(1)
        self.fight.transitions._push_create_room_tp_points.assert_called_once_with()

    # A door opened early passes the room, is saved when the room's end gates it, and fires the modules that follow the wave.
    def test_open_appoint_tp_dir(self):
        self.actions._scene_open_appoint_tp_dir(call("open_appoint_tp_dir", 1, "tpx"))
        self.fight.transitions._push_room_pass_status.assert_called_once_with(1)
        self.fight.transitions._push_create_tp_point.assert_called_once_with("tpx", 1, scripted=True)
        self.assertEqual(self.fight._appoint_tp_dirs_opened, {(1, 3): {1: "tpx"}})
        STORE.set_route_status.assert_called_once_with("a", 1, 3, 4, True)
        self.assertEqual([entry[0] for entry in self.fight.audited], ["appoint_tp", "fired"])

    # A door in a room that must not finish early, or whose script still has an end to run, is created without passing the room.
    def test_open_appoint_tp_dir_keeps_room(self):
        self.fight.current_room_num = 2
        self.actions._scene_open_appoint_tp_dir(call("open_appoint_tp_dir", 2, None))
        self.fight.machine = types.SimpleNamespace(room_ends_from_script=lambda: True)
        self.fight.current_room_num = 3
        self.actions._scene_open_appoint_tp_dir(call("open_appoint_tp_dir", 2, None))
        self.fight.transitions._push_room_pass_status.assert_not_called()
        self.assertEqual(self.fight.transitions._push_create_tp_point.call_args.args[:2], ("tp2", 2))
        self.assertFalse(self.fight.fight_end_seen)

    # The reason a door is created without passing the room is logged.
    # The reasons are a room that must not finish early, and a script with an end to run.
    def test_open_appoint_tp_dir_logs_reason(self):
        self.fight.current_room_num = 2
        self.actions._scene_open_appoint_tp_dir(call("open_appoint_tp_dir", 2, None))
        self.assertTrue(any("room_id=40 is a _CH2_PREMATURE_FINISH_HAZARD_ROOMS member -- creating the TP without flipping" in line
                            for line in self.fight.lines()))
        self.fight.machine = types.SimpleNamespace(room_ends_from_script=lambda: True)
        self.fight.current_room_num = 3
        self.actions._scene_open_appoint_tp_dir(call("open_appoint_tp_dir", 2, None))
        self.assertTrue(any("this room's script still has a FINISH_END to run -- creating the TP without room_pass_status" in line
                            for line in self.fight.lines()))
        self.assertTrue(any("open_appoint_tp_dir(dir=2, name=None) -- flipped room_tp_open + created/revealed TP 'tp2' early" in line
                            for line in self.fight.lines()))

    # A call whose arguments cannot be read is logged and ignored, and a failing door push is logged.
    def test_open_appoint_tp_dir_failures(self):
        broken = types.SimpleNamespace(method="open_appoint_tp_dir", request=types.SimpleNamespace(body={"pack_args": 5}))
        self.actions._scene_open_appoint_tp_dir(broken)
        self.assertTrue(any("open_appoint_tp_dir pack_args decode failed: " in line for line in self.fight.lines()))
        self.assertIn("no usable direction", self.fight.lines()[-1])
        self.fight.transitions._push_create_tp_point.side_effect = RuntimeError("door")
        self.actions._scene_open_appoint_tp_dir(call("open_appoint_tp_dir", 1, "tpx"))
        self.assertIn("open_appoint_tp_dir push failed: door", self.fight.lines()[-1])

    # Without an account the end-gated door is not saved as a route, and the persisted route is logged when it is.
    def test_open_appoint_tp_dir_route(self):
        self.actions._scene_open_appoint_tp_dir(call("open_appoint_tp_dir", 1, "tpx"))
        self.assertTrue(any("open_appoint_tp_dir: persisted route_status 1:3<->4=open (FIGHT_END-gated direction, durable)" in line
                            for line in self.fight.lines()))
        STORE.set_route_status.reset_mock()
        self.fight.account_id = None
        self.actions._scene_open_appoint_tp_dir(call("open_appoint_tp_dir", 1, "tpx"))
        STORE.set_route_status.assert_not_called()

    # A call without a usable direction is ignored.
    def test_open_appoint_tp_dir_unusable(self):
        self.actions._scene_open_appoint_tp_dir(call("open_appoint_tp_dir", None))
        self.fight.transitions._push_create_tp_point.assert_not_called()
        self.assertIn("no usable direction", self.fight.lines()[-1])


# The squad scene calls.
class SquadTest(ActionsCase):
    # In a chapter 3 run a hero going out joins the squad once; a hero already joined is left alone.
    def test_hero_go_out_chapter3(self):
        self.fight._ch3_node_id = 5
        self.actions._scene_hero_go_out(call("hero_go_out", 2, True))
        self.fight.squad._push_ch3_sub_hero_join.assert_called_once_with(2)
        self.fight._ch3_sub_hero_joined = {2}
        self.actions._scene_hero_go_out(call("hero_go_out", 2, True))
        self.assertEqual(self.fight.squad._push_ch3_sub_hero_join.call_count, 1)
        self.assertIn("already joined", self.fight.lines()[-1])

    # In a side story run a hero leaves, and rejoins when its slot has left; without a slot or a side story nothing happens.
    def test_hero_go_out_side_story(self):
        self.fight.machine = types.SimpleNamespace(sub_hero=1)
        self.actions._scene_hero_go_out(call("hero_go_out", 1, False))
        self.fight.squad._push_team_hero_leave.assert_called_once_with(1)
        self.fight._left_slots = {1}
        self.actions._scene_hero_go_out(call("hero_go_out", 1, True))
        self.fight.squad._push_team_hero_rejoin.assert_called_once_with(1)
        self.actions._scene_hero_go_out(call("hero_go_out", None, True))
        self.assertIn("no usable slot", self.fight.lines()[-1])
        self.fight.machine = None
        self.actions._scene_hero_go_out(call("hero_go_out", 1, False))
        self.assertEqual(self.fight.squad._push_team_hero_leave.call_count, 1)

    # In a chapter 1 run (no stage machine, no chapter 3 node) a hero going out joins when the floor reserves a place for one; else nothing happens.
    def test_hero_go_out_chapter1(self):
        self.fight.squad._sub_hero_cfg.return_value = (3, 1001018, 10010100, 5)
        self.actions._scene_hero_go_out(call("hero_go_out", 3, True))
        self.fight.squad._push_ch3_sub_hero_join.assert_called_once_with(3)
        self.fight.squad._sub_hero_cfg.return_value = None
        self.actions._scene_hero_go_out(call("hero_go_out", 3, True))
        self.assertEqual(self.fight.squad._push_ch3_sub_hero_join.call_count, 1)

    # A named hero becomes the controlled one; without a name nothing happens.
    def test_change_appoint_char(self):
        self.actions._scene_change_appoint_char(call("change_appoint_char", 12))
        self.fight.squad._push_appoint_char.assert_called_once_with(12)
        self.actions._scene_change_appoint_char(call("change_appoint_char"))
        self.assertIn("no hero_id", self.fight.lines()[-1])

    # The God skill is turned on or off, and its level is set for the machine's skill or the default; the highest is kept.
    def test_god_skill(self):
        self.actions._scene_enable_god_skill(call("enable_god_skill", 1))
        self.fight.squad._push_enable_god_skill.assert_called_once_with(True)
        self.actions._scene_set_god_skill_level(call("set_god_skill_level", 4))
        self.fight.squad._push_scene_skill.assert_called_with(3001039, 4)
        self.fight.machine = types.SimpleNamespace(god_skill_id=lambda: 77)
        self.actions._scene_set_god_skill_level(call("set_god_skill_level", 2))
        self.fight.squad._push_scene_skill.assert_called_with(77, 2)
        self.assertEqual(self.fight._known_god_skill_level, 4)
        self.actions._scene_set_god_skill_level(call("set_god_skill_level", "x"))
        self.assertIn("no usable level", self.fight.lines()[-1])


# The stage scene calls.
class StageTest(ActionsCase):
    # Waves are counted and audited; only the last one credits the monsters and finishes the room.
    def test_wave_monster_all_killed(self):
        self.actions._scene_wave_monster_all_killed(call("wave_monster_all_killed"))
        self.fight.scene_state._finish_event.assert_not_called()
        self.assertIn("not the room's final wave", self.fight.lines()[-1])
        self.actions._scene_wave_monster_all_killed(call("wave_monster_all_killed"))
        self.fight.scene_state._credit_room_monsters.assert_called_once_with()
        self.fight.scene_state._finish_event.assert_called_once_with(3)
        self.fight.scene_sync._record_wave_clear_func_modules.assert_called_once_with()
        self.assertEqual(self.fight._replay_wave_kills, {(1, 3): 2})
        self.assertEqual(self.fight.audited[-1], ("wave_kill", {"count": 2}))

    # Anomaly damage in the training room is added to the tally and flushed; other fights ignore it.
    def test_training_anomaly_damage(self):
        self.actions._scene_training_anomaly_damage(call("training_anomaly_damage", 5, 2, 30))
        self.fight.training._train_add.assert_called_once_with(5, 30.0, element=2)
        self.fight.training._train_flush.assert_called_once_with()
        self.assertEqual(self.fight._train["anom_logged"], 1)
        self.actions._scene_training_anomaly_damage(call("training_anomaly_damage", 5, 2, 0))
        self.fight.training._is_training_fight.return_value = False
        self.actions._scene_training_anomaly_damage(call("training_anomaly_damage", 5, 2, 30))
        self.assertEqual(self.fight.training._train_add.call_count, 1)

    # A completed task is handed to the battle task banner; a report without one is only logged.
    def test_complete_task(self):
        self.actions._scene_complete_task(call("complete_task", 7))
        self.fight.task_banner._handle_complete_task_report.assert_called_once_with(7)
        self.actions._scene_complete_task(call("complete_task"))
        self.assertIn("no task_id", self.fight.lines()[-1])

    # A placed chest is echoed to the game with its status and audited, unless the account opened it already.
    def test_add_battle_episode_box(self):
        self.actions._scene_add_battle_episode_box(call("add_battle_episode_box", {"id": 9, "pos_key": "p", "is_can_open": True}))
        echoed = self.fight.first("gs2c_call_scene")["pack_args"][0]
        self.assertEqual((echoed["id"], echoed["status"], echoed["pos_key"]), (9, 4, "p"))
        STORE.get_opened_box_ids.return_value = [9]
        self.actions._scene_add_battle_episode_box(call("add_battle_episode_box", {"id": 9}))
        self.assertEqual(len([kind for kind, body in self.fight.events if kind == "gs2c_call_scene"]), 1)
        self.assertEqual([entry[0] for entry in self.fight.audited], ["chest_placed", "chest_placed"])
        self.actions._scene_add_battle_episode_box(call("add_battle_episode_box", {}))
        self.assertIn("missing chest body/id", self.fight.lines()[-1])

    # A chest unlocked or locked in the scene is saved for the account and stops the other handlers; an opened one is left alone.
    def test_change_box_status(self):
        stop = self.actions._scene_change_battle_episode_box_status(call("change_battle_episode_box_status", {"id": 9, "is_can_open": True}))
        self.assertIs(stop, STOP)
        self.fight.scene_state._push_episode_box_state.assert_called_with(9, True)
        STORE.mark_box_unlocked.assert_called_once_with("a", 9)
        self.assertEqual(self.fight._unlocked_boxes, {9})
        self.actions._scene_change_battle_episode_box_status(call("change_battle_episode_box_status", {"id": 9, "is_can_open": False}))
        STORE.unmark_box_unlocked.assert_called_once_with("a", 9)
        self.assertEqual(self.fight._unlocked_boxes, set())
        STORE.get_opened_box_ids.return_value = [9]
        self.actions._scene_change_battle_episode_box_status(call("change_battle_episode_box_status", {"id": 9, "is_can_open": True}))
        self.assertEqual(self.fight.scene_state._push_episode_box_state.call_count, 2)


# The node continue scene call.
class NodeContinueTest(ActionsCase):
    # The first call of a session is only an arrival ping, and the battle task is pushed at once when no guide gates the room.
    def test_first_call(self):
        self.fight._ch2_node_id = 1
        self.actions._scene_chapter_node_continue(call("chapter_node_continue", 1))
        self.assertTrue(self.fight._node_continue_seen)
        self.assertEqual(self.fight._ch2_node_id, 1)
        self.fight.task_banner._push_battle_task.assert_called_once_with()
        self.assertFalse(self.fight.battle_task_pending)

    # A call in a new room moves a chapter 2 run on and tells the gate; a repeat in the same room does not.
    def test_chapter2(self):
        self.fight._ch2_node_id = 1
        self.fight.gate = types.SimpleNamespace(run_state=types.SimpleNamespace(node_id=1), moves=mock.Mock())
        self.actions._scene_chapter_node_continue(call("chapter_node_continue", 1))
        self.fight.current_room_num = 2
        self.actions._scene_chapter_node_continue(call("chapter_node_continue", 1))
        self.assertEqual(self.fight._ch2_node_id, 2)
        self.fight.gate.moves.move_to.assert_called_once_with(2, scope="ch2")
        self.assertEqual(self.fight.audited[-1], ("node", {"node_id": 2, "event": "transition"}))
        self.actions._scene_chapter_node_continue(call("chapter_node_continue", 2))
        self.assertIn("duplicate occurrence", self.fight.lines()[-1])

    # A chapter 3 run moves on to the next node and blocks the way back.
    def test_chapter3(self):
        self.fight._ch3_node_id = 5
        self.actions._scene_chapter_node_continue(call("chapter_node_continue", 5))
        self.actions._scene_chapter_node_continue(call("chapter_node_continue", 5))
        self.assertEqual(self.fight._ch3_node_id, 6)
        self.fight.node_exits._set_ch3_backward_tp_block.assert_called_once_with(6)

    # A room gated by an unfinished guide holds the battle task back until the guide is done.
    def test_gating_guide(self):
        self.fight.scene_state._current_scene_logic_id = lambda: "x.9"
        with mock.patch("time.time", return_value=50.0):
            self.actions._scene_chapter_node_continue(call("chapter_node_continue", 1))
        self.assertTrue(self.fight.battle_task_pending)
        self.assertEqual((self.fight.battle_task_pending_since, self.fight._battle_task_pending_guide_ids), (50.0, {8}))
        self.fight.task_banner._push_battle_task.assert_not_called()
        STORE.get_finished_guide_ids.return_value = [8]
        self.actions._scene_chapter_node_continue(call("chapter_node_continue", 1))
        self.fight.task_banner._push_battle_task.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
