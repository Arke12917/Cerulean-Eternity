# Tests of the login of a fight connection: the token, the restored progress and the answer (fight_connection/fight_login).

import base64
import json
import types
import unittest
from unittest import mock

import support

# The made-up chapter 2 story: node 5 is on floor 100 and ends in room id 52, node 4 (finished) has rooms 40 to 41.
CH2 = support.stub("features.story_data.chapter2", STORY=types.SimpleNamespace(
    node_floors={4: {"scene_map": 100, "first_room_id": 40, "last_room_id": 41}, 5: {"scene_map": 100, "last_room_id": 52}}))
# The made-up rooms: floor 100 has rooms 1, 2 and 3 (room ids 40, 52 and 41), and door 1 of room 2 leads to room 3.
ROOMS = support.stub("features.fight_rooms.data", MAP_CONNECT={100: {
    1: {"logic_num": 40, "connections": {}}, 2: {"logic_num": 52, "connections": {1: {"target_room_num": 3}}}, 3: {"logic_num": 41}}},
    ROOM_EVENTS={52: {"scene_logic_id": "Sc52"}})
# The made-up chapter nodes: finishing node 4 gives God skill level 2, and node 4 owns room id 40 and comes before node 5.
NODES = support.stub("features.chapter_nodes.data", NODE_MIN_GOD_SKILL_LEVEL_ON_FINISH={4: 2, 9: 5}, LAST_ROOM_ID_TO_NODE={40: (4, "ch2")},
                     NODE_CHAIN_INDEX={4: 1, 5: 2}, NODE_BACKTRACK_ROOMS={4: [(100, 2)]},
                     node_logic_range_rooms=lambda floor, first, last: [(first, 1)] if first == 40 else [])
# The made-up connection data: the id of the fast login message and the counter the cipher keys start at.
CONNECTION = support.stub("features.fight_connection.data", FAST_LOGIN_PROTO_ID=649, RC4_COUNTER_START=4)
# The made-up room scripts: room id 40 has one one-shot area, and scene Sc52 manages object "wall" and has a fight end door.
INDEX = support.stub("features.room_scripts.index", ONCE_AREAS={40: ["area_a"]}, ENTRY_OBJECTS={"Sc52": ("wall",)},
                     FIGHT_END_DOORS={"Sc52": [1]})
# The made-up Tome data: stage 23 is a Tome stage.
TOME = support.stub("features.tome_of_fate.data", STAGES={23: {}})
# The made-up account store, whose accounts are all present.
ACCOUNT_STORE = support.stub("account_store", AccountMissing=type("AccountMissing", (Exception,), {}), get_store=mock.Mock())
# The made-up registry of the live sessions.
REGISTRY = mock.Mock()
# The made-up registry module around it.
ACCOUNT_REGISTRY = support.stub("account_registry", REGISTRY=REGISTRY)
# The made-up saved progress of the account.
STATE = support.stub(
    "state_store", get_cleared_room_keys=lambda account: {(100, 1)}, get_finished_node_ids=lambda account: {4},
    get_persisted_scene_vars=lambda account: {"tower": {"t": 1}, "100:2": {"custom": {"c": 2}, "forever": ["f"]}, "bad": {}},
    get_persisted_scene_objs=lambda account: {"100:2": {"wall": True, "door": False}},
    get_route_status=lambda account: {}, set_route_status=mock.Mock(), mark_story_record=mock.Mock(), mark_area_removed=mock.Mock())
# The made-up key exchange, which keeps the numbers readable.
CRYPT = support.stub(
    "skynet_crypt", dhexchange=lambda key: b"X" + key, base64encode=lambda data: data.decode(), base64decode=lambda text: text.encode(),
    dhsecret=lambda client, server: client + server, make_rc4_key=lambda secret, start: (secret, start), RC4=lambda key: ("rc4", key))
# What the real modules are replaced with.
STUBS = {
    "features.story_data.chapter2": CH2, "features.fight_rooms.data": ROOMS, "features.chapter_nodes.data": NODES,
    "features.fight_connection.data": CONNECTION, "features.room_scripts.index": INDEX, "features.tome_of_fate.data": TOME,
    "account_store": ACCOUNT_STORE, "account_registry": ACCOUNT_REGISTRY, "state_store": STATE, "skynet_crypt": CRYPT,
}
# The module of the class, which is forgotten around the import.
MODULES = ["features.fight_connection.fight_login"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_login = support.import_with("features.fight_connection.fight_login", STUBS)    # the module under test
support.forget(*MODULES)


# Packs a token part the way the gate does: json or text, then base64.
def pack(value):
    raw = json.dumps(value) if isinstance(value, dict) else value
    return base64.urlsafe_b64encode(raw.encode()).decode()


# A made-up fight session holding what the login sets and reaches.
class FakeFight(support.RecordingPlayer):
    # Starts with nobody logged in.
    def __init__(self):
        super().__init__("")
        self.addr = "here"    # the address of the connection
        self.hero_uuid = None    # the hero
        self.fight_team = None    # the team
        self.server_key = b"S"    # the server's key half
        self.rc4_w = None    # the cipher to the game
        self.rc4_r = None    # the cipher from the game
        self.logged_in = False    # whether the login finished
        self.current_floor_id = None    # the floor
        self.current_room_num = None    # the room
        self.current_point_id = None    # the stage
        self._ch2_node_id = None    # the chapter 2 node
        self._ch3_node_id = None    # the chapter 3 node
        self._log_authoritative = False    # whether the run log decides the state
        self._cleared_rooms = set()    # the rooms cleared
        self._known_god_skill_level = 0    # the God skill level
        self.room_sync_vars = {}    # the room variables
        self.tower_sync_vars = {}    # the tower variables
        self._forever_vars = {}    # the variables that last
        self._scene_obj_visible = {}    # the scene objects shown or hidden
        self._run_start_ci = None    # where the run started in the node order
        self.fight_end_seen = False    # whether the fight ended
        self.sent_packets = []    # what was sent in plain
        self.tome = types.SimpleNamespace(_curse_ring_floor_idx=None)    # the Tome state
        self.host = mock.Mock()    # the message encoder
        self.host.gen_response.return_value = b"\x01\x02"
        self.run_audit = mock.Mock()    # the run audit
        self.run_audit._has_authoritative_log.return_value = False
        self.run_audit._audit_scope.return_value = "ch2"
        self.scene_state = mock.Mock()    # the scene state
        self.scene_state._current_scene_logic_id.return_value = "Sc52"
        self.squad = mock.Mock()    # the squad
        self.scene_sync = mock.Mock()    # the scene sync

    # Makes up a number for the recovery of a dropped connection.
    def _rec_allocate(self):
        return 77

    # Records what was sent.
    def send_packet(self, packed, proto_id, plain=False):
        self.sent_packets.append((packed, proto_id, plain))


# The tests of the login steps.
class FightLoginTest(unittest.TestCase):
    # A login on a made-up fight.
    def setUp(self):
        self.fight = FakeFight()
        self.login = fight_login.FightLogin(self.fight)
        REGISTRY.reset_mock()
        STATE.set_route_status.reset_mock()
        STATE.mark_story_record.reset_mock()
        STATE.mark_area_removed.reset_mock()

    # The hero is the first part of the token, or hero 1 when that is not a number.
    def test_hero(self):
        self.login._login_read_hero(["12"])
        self.assertEqual(self.fight.hero_uuid, 12)
        self.login._login_read_hero(["x"])
        self.assertEqual(self.fight.hero_uuid, 1)
        self.assertTrue(any("defaulting to 1" in line for line in self.fight.lines()))

    # The account is read from the token, registered as this account's fight session and acquired from the store.
    def test_account(self):
        REGISTRY.get.return_value = None
        self.login._login_read_account(["1", pack("acc")])
        self.assertEqual(self.fight.account_id, "acc")
        REGISTRY.register_fight.assert_called_once_with("acc", self.fight)
        ACCOUNT_STORE.get_store().acquire.assert_called_with("acc")
        self.assertTrue(self.fight._account_acquired)

    # A held-over earlier fight connection of the same account is ended by the new login.
    def test_account_replaces_held_session(self):
        old = mock.Mock(_rec_detached=True)
        REGISTRY.get.return_value = types.SimpleNamespace(fight_session=old)
        self.login._login_read_account(["1", pack("acc")])
        old._rec_kick.assert_called_once_with("replaced by a new fight login")

    # An account that the store does not know is logged and not held.
    def test_account_missing(self):
        REGISTRY.get.return_value = None
        ACCOUNT_STORE.get_store().acquire.side_effect = ACCOUNT_STORE.AccountMissing()
        try:
            self.login._login_read_account(["1", pack("acc")])
        finally:
            ACCOUNT_STORE.get_store().acquire.side_effect = None
        self.assertTrue(any("not in the store" in line for line in self.fight.lines()))

    # The team that the gate chose is read from the token; a broken one is logged.
    def test_team(self):
        self.login._login_read_team(["1", "", pack({"main_pos": 2})])
        self.assertEqual(self.fight.fight_team, {"main_pos": 2})
        self.login._login_read_team(["1", "", "!!"])
        self.assertTrue(any("fight_team" in line for line in self.fight.lines()))

    # The start state names the floor, the room, the stage and the kind of run.
    def test_start_state(self):
        state = {"map_id": 100, "room_num": 2, "point_id": 23, "ch2_node_id": 5, "is_continue": True, "curse_ring_floor_idx": "3",
                 "story_floor_num": "4", "redirect_hazard_room_id": 9, "team_pushed": 1}
        self.login._login_read_start_state(["1", "", "", pack(state)])
        fight = self.fight
        self.assertEqual((fight.current_floor_id, fight.current_room_num, fight.current_point_id), (100, 2, 23))
        self.assertEqual((fight._ch2_node_id, fight._run_is_genuine_continue, fight.tome._curse_ring_floor_idx), (5, True, 3))
        self.assertEqual((fight._story_floor_num, fight._pending_hazard_redirect_room_id, fight._team_pushed_by_gate), (4, 9, True))
        self.assertTrue(any("genuine Continue" in line for line in fight.lines()))

    # The infinite mode counters of the start state are read as numbers.
    def test_start_state_infinite(self):
        self.login._login_read_start_state(["1", "", "", pack({"infinite_floor_idx": "6", "infinite_cum_time": "90"})])
        self.assertEqual((self.fight._infinite_floor_idx, self.fight._infinite_time_base), (6, 90))

    # A fight with no account starts with nothing; one with an account starts from its cleared rooms and God skill level.
    def test_cleared_rooms(self):
        self.login._login_cleared_rooms()
        self.assertEqual(self.fight._cleared_rooms, set())
        self.fight.account_id = "acc"
        self.login._login_cleared_rooms()
        self.assertEqual(self.fight._cleared_rooms, {(100, 1)})
        self.assertEqual(self.fight._known_god_skill_level, 2)

    # An authoritative run log decides the rooms, so the saved ones are not used.
    def test_cleared_rooms_log_decides(self):
        self.fight.account_id = "acc"
        self.fight._log_authoritative = True
        self.login._login_cleared_rooms()
        self.assertEqual(self.fight._cleared_rooms, set())

    # The rooms of a finished earlier node on the floor are marked cleared, entered once, with their one-shot areas removed.
    def test_ch2_preseed(self):
        self.fight.account_id = "acc"
        self.fight._ch2_node_id = 5
        self.fight.current_floor_id = 100
        self.login._login_ch2_preseed({4})
        self.assertIn((100, 1), self.fight._cleared_rooms)
        self.assertEqual(self.fight.room_sync_vars[(100, 1)], {"first_enter": True})
        STATE.mark_story_record.assert_called_once_with("acc", 40, -1)
        STATE.mark_area_removed.assert_called_once_with("acc", 100, 1, "area_a", None)

    # Nothing is seeded when the earlier node was not finished.
    def test_ch2_preseed_unfinished(self):
        self.fight.account_id = "acc"
        self.fight._ch2_node_id = 5
        self.fight.current_floor_id = 100
        self.login._login_ch2_preseed(set())
        self.assertEqual(self.fight._cleared_rooms, set())
        self.assertTrue(any("no prior finished" in line for line in self.fight.lines()))

    # The saved scene variables come back: the tower ones, the room ones and the ones that last.
    def test_restore_scene_vars(self):
        self.fight.account_id = "acc"
        self.login._login_restore_scene_vars()
        self.assertEqual(self.fight.tower_sync_vars, {"t": 1})
        self.assertEqual(self.fight.room_sync_vars[(100, 2)], {"c": 2})
        self.assertEqual(self.fight._forever_vars[(100, 2)], {"f"})

    # The run log decides the variables of a chapter 3 fight, so nothing is restored.
    def test_restore_scene_vars_chapter3(self):
        self.fight.account_id = "acc"
        self.fight.run_audit._audit_scope.return_value = "ch3"
        self.login._login_restore_scene_vars()
        self.assertEqual(self.fight.tower_sync_vars, {})

    # The saved scene objects come back, except the ones the scene manages itself.
    def test_restore_scene_objs(self):
        self.fight.account_id = "acc"
        self.login._login_restore_scene_objs()
        self.assertEqual(self.fight._scene_obj_visible, {(100, 2): {"door": {"visible": False}}})

    # The start room is noted as cleared when it was.
    def test_start_room(self):
        self.fight.current_floor_id, self.fight.current_room_num = 100, 1
        self.fight._cleared_rooms = {(100, 1)}
        self.login._login_start_room()
        self.assertTrue(self.fight.fight_end_seen)

    # The rooms of a finished node that the log lacks are added, and the doors its fight end opens are opened for good.
    def test_backfill_progress(self):
        self.fight.account_id = "acc"
        self.fight._run_start_ci = None
        self.login._login_backfill_progress()
        STATE.set_route_status.assert_called_once_with("acc", 100, 2, 3, True)
        self.assertTrue(any("route_status backfilled" in line for line in self.fight.lines()))

    # Rooms of the node the run starts in, or later ones, are not added as cleared.
    def test_backfill_skips_later_nodes(self):
        self.fight.account_id = "acc"
        self.fight._run_start_ci = 1
        self.login._login_backfill_progress()
        self.assertNotIn((100, 1), self.fight._cleared_rooms)

    # The rooms added to the cleared rooms are logged with the node that owns each.
    def test_backfill_logs_cleared_rooms(self):
        self.fight.account_id = "acc"
        self.fight._run_start_ci = None
        self.login._login_backfill_progress()
        self.assertIn((100, 1), self.fight._cleared_rooms)
        self.assertTrue(any("_cleared_rooms backfilled from persisted cleared_room_keys" in line
                            and "[((100, 1), (4, 'ch2'))]" in line for line in self.fight.lines()))

    # A room of the run's own start node is skipped with a log line, and so are the doors of such a node.
    def test_backfill_logs_skipped_room(self):
        self.fight.account_id = "acc"
        self.fight._run_start_ci = 1
        self.login._login_backfill_progress()
        self.assertTrue(any("SKIPPING (100, 1) (owner node 4 order 1 >= this run's own start order 1" in line
                            for line in self.fight.lines()))
        STATE.set_route_status.assert_not_called()

    # A route already saved, or a door with no target room, is not saved again.
    def test_backfill_routes_known_or_without_target(self):
        self.fight.account_id = "acc"
        self.fight._run_start_ci = None
        with mock.patch.object(STATE, "get_route_status", lambda account: {"100:2-3": True}):
            self.login._login_backfill_progress()
        STATE.set_route_status.assert_not_called()
        with mock.patch.dict(INDEX.FIGHT_END_DOORS, {"Sc52": [7]}):
            self.login._login_backfill_progress()
        STATE.set_route_status.assert_not_called()

    # A store that fails ends the backfills, and each says so in the log.
    def test_backfill_failure_is_logged(self):
        self.fight.account_id = "acc"
        self.fight._run_start_ci = None
        with mock.patch.object(STATE, "get_finished_node_ids", mock.Mock(side_effect=RuntimeError("boom"))):
            self.login._login_backfill_progress()
        lines = self.fight.lines()
        self.assertTrue(any("_cleared_rooms backfill failed: boom" in line for line in lines))
        self.assertTrue(any("route_status backfill failed" in line for line in lines))
        STATE.set_route_status.assert_not_called()

    # The answer is sent in plain with this connection's key half and the recovery number.
    def test_reply(self):
        self.login._login_reply(3)
        self.fight.host.gen_response.assert_called_once_with(
            "c2gs_fast_login_fs", 3, {"errcode": 0, "server_dh_key": "XS", "recover_session": 77})
        self.assertEqual(self.fight.sent_packets, [(b"\x01\x02", 649, True)])

    # With the game's key half both cipher streams start; without it the connection stays plain.
    def test_encryption(self):
        self.login._login_start_encryption("C")
        self.assertEqual(self.fight.rc4_w, ("rc4", (b"CS", 4)))
        self.assertEqual(self.fight.rc4_r, ("rc4", (b"CS", 4)))
        self.fight.rc4_w = None
        self.login._login_start_encryption(None)
        self.assertIsNone(self.fight.rc4_w)
        self.assertTrue(any("staying Plain" in line for line in self.fight.lines()))

    # The whole login of an account-less connection answers, keys, marks the connection logged in and pushes the team.
    def test_whole_login(self):
        token = ":".join(["5", "", pack({"main_pos": 1}), pack({"map_id": 100, "room_num": 1})])
        self.login.handle_fast_login_fs(4, {"client_dh_key": "C", "token": token, "online_scene_uuid": 1})
        fight = self.fight
        self.assertEqual((fight.hero_uuid, fight.fight_team, fight.current_room_num), (5, {"main_pos": 1}, 1))
        self.assertTrue(fight.logged_in)
        self.assertIsNotNone(fight.rc4_w)
        fight.squad._push_create_battle_team.assert_called_once()
        fight.scene_sync._push_story_record.assert_called_once()
        fight.scene_sync._flush_leaked_npcs.assert_called_once_with("fast_login_fs")

    # A failed flush of leaked NPCs is logged and does not stop the login.
    def test_leaked_npc_flush_failure(self):
        self.fight.scene_sync._flush_leaked_npcs.side_effect = RuntimeError("boom")
        self.login.handle_fast_login_fs(4, {"token": "1"})
        self.assertTrue(self.fight.logged_in)
        self.assertTrue(any("leaked-NPC flush at login failed: boom" in line for line in self.fight.lines()))


if __name__ == "__main__":
    unittest.main()
