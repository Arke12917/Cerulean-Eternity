# Tests of the room state of a fight: variables, finish conditions, the clock and the stage chests.

import types
import unittest
from unittest import mock

import support

# The made-up room tables: room 2 of floor 1 is room 40 of scene "S", and its finish conditions are an item pickup and a kill all.
FIGHT_ROOMS = support.stub(
    "features.fight_rooms.data",
    MAP_CONNECT={1: {2: {"logic_num": 40}, 4: {"x": 1}}},
    ROOM_EVENTS={40: {"scene_logic_id": "S"}},
    FINISH_CONDITIONS={40: {1: {"ItemId": 9}, 2: {}}},
    MONSTER_TOTALS={40: 12},
    CHEST_AWARDS={70: [{"id": 5, "count": 3}, {"id": 1500, "count": 2}, {"id": 6, "count": 0}]},
    FINISH_GAIN_ITEM=1, FINISH_KILL_ALL=2, FINISH_TIME_OUT=3, FINISH_USE_NPC=4, FINISH_STORY_END=5, FINISH_ENTER_ROOM=6,
    FINISH_TIMELINE_END=7, FINISH_STORY_BEGIN=8)
# The made-up scene index: scene "S" has NPC events and air wall groups.
INDEX = support.stub(
    "features.room_scripts.index",
    NPC_EVENTS={"S": {5: [{"cv": "", "inc": False}], 6: [{"cv": "v", "inc": False}], 7: [{"cv": "v", "inc": True}]}},
    ENTRY_AIR_WALLS={"S": {3, 1}})
# The made-up chapter nodes: room 40 ends node 7 of the first chapter, node 3 of chapter 2 and node 4 of chapter 3.
NODES = support.stub(
    "features.chapter_nodes.data",
    CHAPTER2=types.SimpleNamespace(last_room_to_node={40: (3, "c")}), CHAPTER3=types.SimpleNamespace(last_room_to_node={40: (4, "d")}),
    NODE_SETTLE_ON_TP_NODE_IDS={8, 3}, LAST_ROOM_ID_TO_NODE={40: (7, "a")}, NODE_EXIT_ON_FIGHT_END={}, NODE_EXIT_BY_ROOM={})
# The made-up storage, which records what is asked of it.
STORE = mock.Mock()
STORE.get_opened_box_ids.return_value = []
STORE.get_infinite_active_run.return_value = {"run": 1}
# The made-up modules the four classes import.
STUBS = {
    "features.fight_rooms.data": FIGHT_ROOMS, "features.room_scripts.index": INDEX, "features.chapter_nodes.data": NODES,
    "features.battle_pass.rules": support.stub("features.battle_pass.rules", COND_KILL_MONSTER=9),
    "features.combat_energy.data": support.stub("features.combat_energy.data", ULT=108, ULT_MAX=109),
    "features.brute_force.data": support.stub("features.brute_force.data", STAGES={8}),
    "state_store": STORE,
    "core.seri": support.stub("core.seri", pack=lambda *args: args, unpack=lambda value: value),
}
# The modules of the four classes, which are forgotten around the import.
MODULES = ["features.room_scripts.fight_scene_state", "features.fight_rooms.fight_finish", "features.fight_connection.fight_clock",
           "features.fight_rooms.fight_boxes"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_scene_state = support.import_with("features.room_scripts.fight_scene_state", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session holding the room the player is in and what the classes read.
class FakeFight(support.RecordingPlayer):
    BATTLE_EPISODE_BOX_STATE_OPEN_INTERACTIVE = 2    # the chest state the real session has
    BATTLE_EPISODE_BOX_STATE_ALREADY_INTERACTIVE = 3    # the opened chest state the real session has

    # Starts on floor 1, room 2 of stage 3 with hero 1 and no gate session.
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 1    # the floor
        self.current_room_num = 2    # the room
        self.current_point_id = 3    # the stage
        self.tower_sync_vars = {"a": 1}    # the tower variables
        self.room_sync_vars = {(1, 2): {"a": 9, "b": 2}}    # the room variables
        self._cleared_rooms = set()    # the rooms cleared
        self._air_wave_groups_to_close = []    # the air wall groups to close
        self._ch2_node_id = None    # the chapter 2 node
        self._ch3_node_id = None    # the chapter 3 node
        self._hero_uuid_to_buddy_id = {1: 11}    # the heroes
        self._hero_hp = {}    # the hero hit points
        self._weekly_hp_max = {}    # the full hit points
        self._energy_ult = {}    # the ultimate meters
        self._energy_ult_max = {}    # their sizes
        self._energy_extra = {}    # the gain bonuses
        self._attr_seen = set()    # the heroes that reported
        self._attr_sync_locked = False    # whether reports are ignored
        self._hud_stop_use_time = None    # the HUD timer's stop report
        self._indep_fight_start_time = None    # the start of the fight clock
        self._indep_paused_at = None    # when the clock was paused
        self.gate = None    # the gate session
        self.replies = []    # the answers sent
        self.audited = []    # the audit events
        self.node_exits = mock.Mock()    # the node exits

    # The gate session, if any.
    def _gate_session(self):
        return self.gate

    # Records an answer.
    def send_reply(self, name, session_id, body, proto_id):
        self.replies.append((name, session_id, body, proto_id))

    # The run audit, which is this made-up session itself, as it records the audit calls.
    @property
    def run_audit(self):
        return self

    # Records an audit event.
    def _audit(self, kind, data=None):
        self.audited.append(kind)


# A made-up request as the router hands it over.
def request(body):
    return types.SimpleNamespace(name="c2gs_x", proto_id=7, session_id=5, body=body)


# The scene state's variables, ids and pushes.
class SceneStateTest(unittest.TestCase):
    # Starts a scene state on a fresh fight.
    def setUp(self):
        STORE.reset_mock()
        STORE.get_opened_box_ids.return_value = []
        self.fight = FakeFight()
        self.state = fight_scene_state.SceneState(self.fight)

    # The room's variables are laid over the tower's.
    def test_scene_vars(self):
        self.assertEqual(self.state._current_scene_vars(), {"a": 9, "b": 2})
        self.fight.current_room_num = 9
        self.assertEqual(self.state._current_scene_vars(), {"a": 1})

    # A room's scene id comes from its logic number; a room without a map entry uses its own number, and a broken one has none.
    def test_scene_logic_id(self):
        self.assertEqual(self.state._current_scene_logic_id(), "S")
        self.assertEqual(self.state._current_scene_logic_id(1, 2), "S")
        self.assertIsNone(self.state._current_scene_logic_id(1, 3))
        self.assertIsNone(self.state._current_scene_logic_id(1, 4))

    # Talking to an NPC does something unless no event applies or only once-only ones do; unknown NPCs and errors count as doing.
    def test_interact(self):
        self.assertTrue(self.state._interact_would_do_something(5))
        self.assertTrue(self.state._interact_would_do_something(404))
        self.fight.room_sync_vars[(1, 2)] = {}
        self.assertFalse(self.state._interact_would_do_something(6))
        self.assertFalse(self.state._interact_would_do_something(7))
        self.fight.room_sync_vars[(1, 2)] = {"v": True}
        self.assertTrue(self.state._interact_would_do_something(6))
        self.assertFalse(self.state._interact_would_do_something(7))
        self.fight.room_sync_vars = None
        self.assertTrue(self.state._interact_would_do_something(6))
        self.assertIn("defaulting to consume", self.fight.lines()[-1])

    # The plain pushes carry their arguments to the game.
    def test_pushes(self):
        self.state._push_set_sync_var("k", 5)
        self.state._push_close_air_wave_group("4")
        self.state._push_chapter_node_save(3, ["r"])
        self.state._push_tower_mark_statuses(True)
        self.state._push_refresh_roominfo_battle({"room_num": 2, "room_id": 40})
        calls = [body["pack_args"] for kind, body in self.fight.events if kind == "gs2c_call_scene"]
        self.assertEqual(calls, [("k", 5), (4,)])
        self.assertEqual(self.fight.first("gs2c_chapter_node_save"), {"node_id": 3, "result_list": ["r"], "max_node_id": 3})
        self.assertEqual(self.fight.first("gs2c_tower_mark_statuses"), {"skip_finish_anim": True})
        self.assertEqual(self.fight.first("gs2c_refresh_roominfo_battle"), {"room_info": {"room_num": 2, "room_id": 40}})

    # A cleared room queues the closing of its air wall groups; a room not cleared does not.
    def test_air_wave_queue(self):
        self.state._maybe_queue_air_wave_group_close(1, 2, "enter")
        self.assertEqual(self.fight._air_wave_groups_to_close, [])
        self.fight._cleared_rooms.add((1, 2))
        self.state._maybe_queue_air_wave_group_close(1, 2, "enter")
        self.assertEqual(self.fight._air_wave_groups_to_close, [1, 3])
        self.state._maybe_queue_air_wave_group_close(1, 3, "enter")
        self.assertEqual(self.fight._air_wave_groups_to_close, [1, 3])


# The room finish behaviour.
class FinishTest(unittest.TestCase):
    # Starts a scene state on a fresh fight.
    def setUp(self):
        STORE.reset_mock()
        self.fight = FakeFight()
        self.state = fight_scene_state.SceneState(self.fight)

    # The room's declared conditions start unmet and are kept while the player stays; a cleared room has none.
    def test_conditions(self):
        conditions = self.state._get_room_finish_conditions()
        self.assertEqual(conditions, {1: {"parameter": {"ItemId": 9}, "state": False}, 2: {"parameter": {}, "state": False}})
        self.assertIs(self.state._get_room_finish_conditions(), conditions)
        self.fight.current_room_num = 5
        self.assertEqual(self.state._get_room_finish_conditions(), {})
        self.fight.current_room_num = 2
        self.fight._cleared_rooms.add((1, 2))
        self.assertEqual(self.state._get_room_finish_conditions(), {})

    # Only the right item meets the item condition; all met finishes the room: it is cleared and its node is saved.
    def test_finish_room(self):
        self.state._finish_event(1, 8)
        self.state._finish_event(2)
        self.assertEqual(self.fight._cleared_rooms, set())
        self.state._finish_event(1, 9)
        self.assertEqual(self.fight._cleared_rooms, {(1, 2)})
        STORE.mark_room_cleared.assert_called_once_with("a", 1, 2)
        self.assertEqual(self.fight.audited, ["room_cleared"])
        self.fight.node_exits._handle_node_exit_bookkeeping.assert_called_once_with({"node_id": 7, "tag": "a", "via": "derived-tracker"})
        self.state._finish_event(404)

    # A condition type nobody declared changes nothing, and each kind of value is matched against its own parameter.
    def test_match_kinds(self):
        FIGHT_ROOMS.FINISH_CONDITIONS[40] = {4: {"NpcId": 3}, 5: {"StoryId": 6}, 7: {"TimeLineId": 8}, 8: {"StoryId": 1}}
        self.state._finish_event(4, 2)
        self.state._finish_event(5, 6)
        self.state._finish_event(7, 8)
        self.state._finish_event(8, None)
        met = {kind: cond["state"] for kind, cond in self.state._room_finish_conditions.items()}
        self.assertEqual(met, {4: False, 5: True, 7: True, 8: False})
        FIGHT_ROOMS.FINISH_CONDITIONS[40] = {1: {"ItemId": 9}, 2: {}}

    # A chapter 2 or 3 node ends through its own exit, unless the node exits through a door.
    def test_derived_chapters(self):
        self.fight._ch2_node_id = 5
        self.state._on_derived_room_finished()
        self.fight.node_exits._handle_ch2_node_exit.assert_not_called()
        self.assertIn("NOT settling here", self.fight.lines()[-1])
        NODES.NODE_SETTLE_ON_TP_NODE_IDS.discard(3)
        self.state._on_derived_room_finished()
        self.fight.node_exits._handle_ch2_node_exit.assert_called_once_with({"node_id": 3, "tag": "c"})
        NODES.NODE_SETTLE_ON_TP_NODE_IDS.add(3)
        self.fight._ch2_node_id = None
        self.fight._ch3_node_id = 4
        self.state._on_derived_room_finished()
        self.fight.node_exits._handle_ch3_node_exit.assert_called_once_with({"node_id": 4, "tag": "d"})

    # A failing chapter exit is logged with the chapter it belongs to, and a chapter 3 node with a door waits for the crossing.
    def test_derived_chapter_failures(self):
        NODES.NODE_SETTLE_ON_TP_NODE_IDS.discard(3)
        self.fight._ch2_node_id = 5
        self.fight.node_exits._handle_ch2_node_exit.side_effect = RuntimeError("two")
        self.state._on_derived_room_finished()
        NODES.NODE_SETTLE_ON_TP_NODE_IDS.add(3)
        lines = self.fight.lines()
        self.assertIn("DERIVED tracker (CH2): room (floor=1, room_num=2, logic_num=40) satisfied all declared conditions. "
                      "ch2 exit match=(3, 'c')", lines[0])
        self.assertIn("DERIVED-tracker ch2 node-exit failed for node 3 (c): two", lines[-1])
        self.fight._ch2_node_id = None
        self.fight._ch3_node_id = 4
        self.fight.node_exits._handle_ch3_node_exit.side_effect = RuntimeError("three")
        self.state._on_derived_room_finished()
        self.assertIn("DERIVED-tracker ch3 node-exit failed for node 4 (d): three", self.fight.lines()[-1])
        NODES.NODE_SETTLE_ON_TP_NODE_IDS.add(4)
        self.fight.node_exits._handle_ch3_node_exit.reset_mock()
        self.state._on_derived_room_finished()
        NODES.NODE_SETTLE_ON_TP_NODE_IDS.discard(4)
        self.fight.node_exits._handle_ch3_node_exit.assert_not_called()
        self.assertIn("DERIVED tracker (CH3): node 4 (d) has a real TpDir -- NOT settling here", self.fight.lines()[-1])

    # Without an account a chapter exit settles nothing.
    def test_derived_chapters_without_account(self):
        NODES.NODE_SETTLE_ON_TP_NODE_IDS.discard(3)
        self.fight.account_id = None
        self.fight._ch2_node_id = 5
        self.state._on_derived_room_finished()
        NODES.NODE_SETTLE_ON_TP_NODE_IDS.add(3)
        self.fight.node_exits._handle_ch2_node_exit.assert_not_called()

    # The plain room finish says whether the node match agrees with the older exit tables, and logs a failing bookkeeping.
    def test_derived_plain_room_logs(self):
        self.state._on_derived_room_finished()
        self.assertIn("LAST_ROOM_ID_TO_NODE match=(7, 'a'), existing hardcoded entry (either table)=None "
                      "(MISMATCH -- investigate)", self.fight.lines()[0])
        NODES.NODE_EXIT_ON_FIGHT_END[(1, 2)] = {"node_id": 7}
        self.fight.node_exits._handle_node_exit_bookkeeping.side_effect = RuntimeError("book")
        try:
            self.state._on_derived_room_finished()
        finally:
            del NODES.NODE_EXIT_ON_FIGHT_END[(1, 2)]
        self.assertIn("(AGREE)", self.fight.lines()[-2])
        self.assertIn("DERIVED-tracker-driven node-exit bookkeeping failed for node 7 (a)", self.fight.lines()[-1])
        self.assertIn(": book", self.fight.lines()[-1])

    # Without an account the plain room finish only logs.
    def test_derived_plain_room_without_account(self):
        self.fight.account_id = None
        self.fight._cleared_rooms = set()
        self.state._on_derived_room_finished()
        self.assertEqual(self.fight._cleared_rooms, set())
        self.fight.node_exits._handle_node_exit_bookkeeping.assert_not_called()
        self.assertEqual(len(self.fight.lines()), 1)

    # A node that exits through a door is not settled when its room is finished.
    def test_derived_door_node(self):
        NODES.LAST_ROOM_ID_TO_NODE[40] = (8, "z")
        self.state._on_derived_room_finished()
        self.fight.node_exits._handle_node_exit_bookkeeping.assert_not_called()
        self.assertEqual(self.fight._cleared_rooms, {(1, 2)})
        NODES.LAST_ROOM_ID_TO_NODE[40] = (7, "a")

    # The conditions of nothing are not met.
    def test_check_conditions(self):
        self.assertFalse(self.state._check_finish_condition({}))
        self.assertFalse(self.state._check_finish_condition({1: {"state": True}, 2: {"state": False}}))
        self.assertTrue(self.state._check_finish_condition({1: {"state": True}}))

    # Clearing a room counts its monsters toward the pass tasks when a gate session is there.
    def test_credit_monsters(self):
        self.state._credit_room_monsters()
        self.fight.gate = types.SimpleNamespace(battle_pass=mock.Mock())
        self.state._credit_room_monsters()
        self.fight.gate.battle_pass.count.assert_called_once_with(9, 12)
        self.fight.current_room_num = 9
        self.state._credit_room_monsters()
        self.fight.gate.battle_pass.count.assert_called_once()


# The fight clock's behaviour.
class ClockTest(unittest.TestCase):
    # Starts a scene state on a fresh fight.
    def setUp(self):
        self.fight = FakeFight()
        self.state = fight_scene_state.SceneState(self.fight)

    # The clear time is the HUD timer's stop report, else the end report, else the wall clock.
    def test_clear_time(self):
        with mock.patch("time.time", return_value=130.0):
            self.assertEqual(self.state._hud_clear_time({"pack_args": [0, 0, 45.0]}, 100.0)[0], 45.0)
            self.assertEqual(self.state._hud_clear_time({"pack_args": [0, 0, None]}, 100.0)[0], 30.0)
            self.assertEqual(self.state._hud_clear_time({}, 100.0)[0], 30.0)
            self.fight._hud_stop_use_time = 20
            secs, how = self.state._hud_clear_time({"pack_args": [0, 0, 45.0]}, 100.0)
        self.assertEqual(secs, 20)
        self.assertIn("stop_fight_time", how)

    # The fight's own clock stops while paused and is 0 before the fight starts.
    def test_elapsed(self):
        self.assertEqual(self.state._indep_elapsed(), 0)
        self.fight._indep_fight_start_time = 100.0
        with mock.patch("time.time", return_value=130.9):
            self.assertEqual(self.state._indep_elapsed(), 30)
        self.fight._indep_paused_at = 110.0
        self.assertEqual(self.state._indep_elapsed(), 10)

    # A hero's first attribute report sets its health and energy meters; later ones, other units and a locked sync are ignored.
    def test_attr_report(self):
        self.state._on_attr_report(1, {1: 500, 108: 30, 109: 200, 147: 5, 148: 6})
        self.assertEqual((self.fight._hero_hp, self.fight._weekly_hp_max), ({1: 500}, {1: 500}))
        self.assertEqual((self.fight._energy_ult, self.fight._energy_ult_max, self.fight._energy_extra), ({1: 30.0}, {1: 200.0}, {1: (5.0, 6.0)}))
        self.state._on_attr_report(1, {1: 1})
        self.state._on_attr_report(2, {1: 1})
        self.assertEqual(self.fight._hero_hp, {1: 500})
        self.fight._attr_seen.clear()
        self.fight._attr_sync_locked = True
        self.state._on_attr_report(1, {1: 7})
        self.assertEqual(self.fight._hero_hp, {1: 500})

    # An endless run can be resumed on a Brute Force stage of an account with a run in progress.
    def test_infinite_resumable(self):
        self.assertFalse(self.state._infinite_run_resumable())
        self.fight.current_point_id = 8
        self.assertTrue(self.state._infinite_run_resumable())
        STORE.get_infinite_active_run.return_value = None
        self.assertFalse(self.state._infinite_run_resumable())
        STORE.get_infinite_active_run.return_value = {"run": 1}


# The stage chests' behaviour.
class BoxesTest(unittest.TestCase):
    # Starts a scene state on a fresh fight.
    def setUp(self):
        STORE.reset_mock()
        STORE.get_opened_box_ids.return_value = []
        self.fight = FakeFight()
        self.state = fight_scene_state.SceneState(self.fight)

    # The chest state sent depends on whether it can be opened.
    def test_box_state(self):
        self.state._push_episode_box_state(70, True)
        self.state._push_episode_box_state(70, False)
        self.assertEqual([body["pack_args"] for kind, body in self.fight.events if kind == "gs2c_call_scene"],
                         [({"id": 70, "status": 2},), ({"id": 70, "status": 1},)])

    # The awards of a chest go through the gate session, or straight into the account when there is none; empty ones are skipped.
    def test_grant_awards(self):
        self.fight.gate = types.SimpleNamespace(fight_link=mock.Mock())
        self.state._grant_chest_awards(70)
        self.fight.gate.fight_link.grant_chest.assert_called_once_with(70, [(5, 3), (1500, 2)])
        self.fight.gate = None
        self.state._grant_chest_awards(70)
        STORE.add_res_amount.assert_called_once_with("a", 5, 3)
        STORE.add_bag_item.assert_called_once_with("a", 1500, 2)
        self.state._grant_chest_awards(404)
        self.assertIn("WARNING", self.fight.lines()[-1])

    # The first opening of a chest grants its awards, tells the gate and the codex; a second one only tells the scene.
    def test_open_box(self):
        self.fight.gate = types.SimpleNamespace(fight_link=mock.Mock(), achievements=mock.Mock())
        self.state._on_battle_episode_box(request({"id": 70}))
        self.fight.gate.fight_link.grant_chest.assert_called_once()
        self.fight.gate.achievements.push_progress.assert_called_once_with({1143})
        STORE.mark_box_opened.assert_called_once_with("a", 70)
        self.assertEqual(self.fight.first("gs2c_episode_box_data"), {"box_id": 70, "is_building": False})
        statuses = [body["pack_args"] for kind, body in self.fight.events if kind == "gs2c_call_scene"]
        self.assertEqual(statuses[0][0], {"id": 70, "status": 3})
        self.assertEqual(self.fight.replies[0], ("c2gs_x", 5, {"errcode": 0}, 7))
        STORE.get_opened_box_ids.return_value = [70]
        self.state._on_battle_episode_box(request({"id": 70}))
        self.fight.gate.fight_link.grant_chest.assert_called_once()

    # A request without an id is only answered.
    def test_open_box_without_id(self):
        self.state._on_battle_episode_box(request({}))
        self.assertEqual(self.fight.sent(), [])
        self.assertEqual(len(self.fight.replies), 1)


if __name__ == "__main__":
    unittest.main()
