# Tests of the NPC scene calls and NPC messages of a fight (features/room_scripts/fight_npc_calls and fight_npc_messages).

import sys
import types
import unittest
from unittest import mock

import support

# The made-up room script settings: the kinds of NPCs, where scene NPC numbers start and a moved NPC.
SETTINGS = support.stub("features.room_scripts.data", NPC_KINDS={50: 4}, SCENE_NPC_NUMBERS_FROM=1000, NPC_POSITION_OVERRIDES={(1, 2, 8): "moved"})
# The made-up scene index: unit 60 is an escort, and NPC "Calm" in scene "S" is a calming hit NPC.
INDEX = support.stub("features.room_scripts.index", ESCORT_UNITS={60}, CALMING_HITS={"S": {"Calm": True}})
# The made-up kinds of events.
KINDS = support.stub("features.room_scripts.kinds", Event=types.SimpleNamespace(ON_HIT_NPC=9))
# The made-up room tables: enemies below level 30 set the level the escorts are scaled to.
TABLES = support.stub("features.room_scripts.tables", ESCORT_LEVEL=30)
# The made-up archive rules: enemy 70 has an intel entry.
ARCHIVE = support.stub("features.archive.rules", ENEMY_INTEL_IDS={70})
# The made-up storage, which records what is asked of it.
STORE = mock.Mock()
# The made-up account registry, which lists the units left behind per account.
REGISTRY = support.stub("account_registry", LEAKED_NPCS={})
# The made-up co-op lobby.
COOP = mock.Mock()
# What the real modules are replaced with.
STUBS = {
    "features.room_scripts.data": SETTINGS, "features.room_scripts.index": INDEX, "features.room_scripts.kinds": KINDS,
    "features.room_scripts.tables": TABLES, "features.archive.rules": ARCHIVE, "state_store": STORE, "account_registry": REGISTRY,
    "core.seri": support.stub("core.seri", pack=lambda *args: args, unpack=lambda value: value),
}
# The modules of the two classes, which are forgotten around the import.
MODULES = ["features.room_scripts.fight_npc_calls", "features.room_scripts.fight_npc_messages"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_npc_calls = support.import_with("features.room_scripts.fight_npc_calls", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session holding the room, the NPC bookkeeping and the features the NPC calls reach.
class FakeFight(support.RecordingPlayer):
    _CHAR_STATE_DIE = 5    # the status of a dead unit

    # Starts on floor 1, room 2 with hero uuid 1 and nothing remembered.
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 1    # the floor
        self.current_room_num = 2    # the room
        self.hero_uuid = 1    # the hero
        self._active_hero_uuid = None    # the hero the player controls
        self._scene_enemy_ids = set()    # the enemy resources seen
        self._npc_info = {}    # the units by uuid
        self._interacted_npc_ids = set()    # the NPCs talked to
        self._room_func_npcs = {}    # the talk NPCs of the rooms
        self._server_save_npc = {}    # the NPCs the server saved
        self._replay_server_save_npc = {}    # the NPCs the replay saved
        self._exhibition_npc_removed = set()    # the exhibition NPCs removed
        self._exhibition_npc_event_names = {}    # their event names
        self._exhibition_npc_oneshot = set()    # the one-shot ones
        self._exhibition_npc_fired = set()    # the ones that fired
        self._appoint_rejoin_wait = None    # the rejoin held back
        self._friendly_npcs = {}    # the friendly units
        self.audited = []    # the audit events
        self.replies = []    # the answers sent
        self.gate = None    # the gate session
        self.combat = mock.Mock()    # the hero combat
        self.squad = mock.Mock()    # the squad
        self.scene_sync = mock.Mock()    # the scene sync
        self.scene_sync._func_npc_end_module.return_value = None
        self.scene_sync._is_repeatable_func_npc.return_value = False
        self.scene_state = mock.Mock(_current_scene_logic_id=lambda: "S")    # the scene state
        self.tome = types.SimpleNamespace(_curse_ring_enemy_uuids=set())    # the Tome state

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
        self.audited.append((kind, data))

    # Records a fired scene event.
    def _audit_event_fired(self, kind, **keywords):
        self.audited.append(("fired", kind, keywords))


# A made-up scene call: its method and the packed arguments, which `seri.unpack` returns as they are.
def call(method, *args):
    return types.SimpleNamespace(method=method, request=types.SimpleNamespace(body={"pack_args": list(args)}))


# A made-up request as the router hands it over.
def request(body):
    return types.SimpleNamespace(name="c2gs_x", proto_id=7, session_id=5, body=body)


# The NPC scene calls' behaviour.
class NpcCallsTest(unittest.TestCase):
    # Starts the NPC calls on a fresh fight.
    def setUp(self):
        STORE.reset_mock()
        REGISTRY.LEAKED_NPCS.clear()
        self.fight = FakeFight()
        self.npcs = fight_npc_calls.NpcCalls(self.fight)

    # A unit that dies in a scene call is recorded as dead with its attacker; other statuses are not.
    def test_set_npc_status(self):
        self.npcs._scene_set_npc_status(call("set_npc_status", 3, 5, 4))
        self.fight.combat._record_hero_death.assert_called_once_with(3, "call_scene", 4)
        self.npcs._scene_set_npc_status(call("set_npc_status", 3, 1))
        self.assertEqual(self.fight.combat._record_hero_death.call_count, 1)

    # A scene NPC is added with the camp the game uses and a number of ours; a config without a name is only logged.
    def test_creat_scene_npc(self):
        cfg = {"ObjName": "o", "LevelObjName": "l", "NpcId": 5, "Camp": 2, "Level": 3, "Impenetrable": True}
        self.npcs._scene_creat_scene_npc(call("creat_scene_npc", cfg))
        self.npcs._scene_creat_scene_npc(call("creat_scene_npc", dict(cfg, Camp=4)))
        self.npcs._scene_creat_scene_npc(call("creat_scene_npc", {"NpcId": 1}))
        packed = [body["pack_args"] for kind, body in self.fight.events if kind == "gs2c_call_scene"]
        self.assertEqual(packed, [("o", "l", 5, 0, 1, 3, False, 1001), ("o", "l", 5, 0, 2, 3, False, 1002)])
        self.assertIn("unusable pack_args", self.fight.lines()[-1])

    # A remembered NPC is kept and audited, and a replay's triggered state is asserted again.
    def test_add_server_save_npc(self):
        self.fight._replay_server_save_npc = {(1, 2): {"n": {"can_hit": True}}}
        self.npcs._scene_add_server_save_npc(call("add_server_save_npc", "n", {"type": 1, "res_id": 4}))
        self.assertEqual(self.fight._server_save_npc, {(1, 2): {"n": {"type": 1, "res_id": 4, "can_hit": True}}})
        self.assertEqual(self.fight.first("gs2c_call_scene")["pack_args"], ("n", True))
        self.assertEqual(self.fight.audited[0][0], "server_save_npc")
        self.npcs._scene_add_server_save_npc(call("add_server_save_npc", "m", {"type": 1}))
        self.npcs._scene_add_server_save_npc(call("add_server_save_npc", "", None))
        self.assertIn("unusable pack_args", self.fight.lines()[-1])

    # A later add keeps the can-hit state a call already set.
    def test_add_server_save_npc_keeps_can_hit(self):
        self.fight._server_save_npc = {(1, 2): {"n": {"can_hit": False}}}
        self.npcs._scene_add_server_save_npc(call("add_server_save_npc", "n", {"res_id": 4}))
        self.assertEqual(self.fight._server_save_npc[(1, 2)]["n"], {"res_id": 4, "can_hit": False})

    # The can-hit state is folded into the remembered NPC, and a calming hit is audited once.
    def test_set_cd_npc_can_hit(self):
        self.npcs._scene_set_cd_npc_can_hit(call("set_cd_npc_can_hit", "Calm", True))
        self.npcs._scene_set_cd_npc_can_hit(call("set_cd_npc_can_hit", "Calm", True))
        self.assertEqual(self.fight._server_save_npc[(1, 2)]["Calm"], {"can_hit": True})
        self.assertEqual([entry[0] for entry in self.fight.audited], ["server_save_npc", "fired", "server_save_npc"])
        self.npcs._scene_set_cd_npc_can_hit(call("set_cd_npc_can_hit", "Other", None))
        self.npcs._scene_set_cd_npc_can_hit(call("set_cd_npc_can_hit", 5, True))
        self.assertIn("unusable pack_args", self.fight.lines()[-1])

    # A talk NPC is added, as done when it was talked to already, and remembered for the room; a chain end is not remembered.
    def test_add_functional_npc_new(self):
        self.fight._interacted_npc_ids = {(1, 2, 7)}
        self.npcs._scene_add_functional_npc_new(call("add_functional_npc_new", 7, "pos", 1, "name"))
        self.fight.scene_sync._push_add_functional_npc.assert_called_with(7, "pos", 1, True, {"name": "name"})
        self.assertEqual(self.fight._room_func_npcs[(1, 2)][7]["kind"], "new")
        self.assertEqual(self.fight.audited[-1][0], "npc_spawn")
        self.fight.scene_sync._func_npc_end_module.return_value = "end"
        self.npcs._scene_add_functional_npc_new(call("add_functional_npc_new", 9, "pos", 1, "n"))
        self.assertNotIn(9, self.fight._room_func_npcs[(1, 2)])
        self.npcs._scene_add_functional_npc_new(call("add_functional_npc_new", None, None))
        self.assertIn("missing npc_id/pos_key", self.fight.lines()[-1])

    # A behavior NPC is added at its overridden position when the room has one.
    def test_add_functional_npc(self):
        self.npcs._scene_add_functional_npc(call("add_functional_npc", 0, "pos", "face", {"npc_id": 8}))
        self.fight.scene_sync._push_add_functional_npc.assert_called_with(8, "moved", "face", False, {})
        self.assertEqual(self.fight._room_func_npcs[(1, 2)][8]["pos_key"], "moved")
        self.npcs._scene_add_functional_npc(call("add_functional_npc", 0, "pos", "face", {}))
        self.assertIn("missing npc_id", self.fight.lines()[-1])

    # Exhibition NPCs are remembered by name and event, and removed by name once each.
    def test_exhibition_npcs(self):
        cfg = {"InteractionArea": 1, "UseEffect": 2, "IsHasAction": 3, "LongPress": 4}
        self.npcs._scene_add_exhibition_functional_npc(call("add_exhibition_functional_npc", 5, "pos", 0, "ex", cfg, True, "ev"))
        self.assertEqual(self.fight._exhibition_npc_event_names, {5: "ev"})
        self.assertEqual(self.fight._exhibition_npc_oneshot, {5})
        sent = self.fight.scene_sync._push_add_functional_npc.call_args.args
        self.assertEqual((sent[:4], sent[4]["npc_type"], sent[4]["npc_name"]), ((5, "pos", 0, False), 14, "ex"))
        self.npcs._scene_remove_exhibition_npc(call("remove_exhibition_npc", "ex"))
        self.fight.scene_sync._push_remove_functional_npc.assert_called_once_with(5)
        self.npcs._scene_remove_exhibition_npc(call("remove_exhibition_npc", "ex"))
        self.fight.scene_sync._push_remove_functional_npc.assert_called_once()
        self.npcs._scene_add_exhibition_functional_npc(call("add_exhibition_functional_npc", 6, None, 0, "x", None))
        self.assertIn("missing npc_id/pos_key/cfg", self.fight.lines()[-1])


# The NPC messages' behaviour.
class NpcMessagesTest(unittest.TestCase):
    # Starts the NPC calls on a fresh fight, with the co-op lobby made up.
    def setUp(self):
        STORE.reset_mock()
        REGISTRY.LEAKED_NPCS.clear()
        COOP.reset_mock()
        patch = mock.patch.dict(sys.modules, support.coop_stubs(COOP))
        patch.start()
        self.addCleanup(patch.stop)
        self.fight = FakeFight()
        self.npcs = fight_npc_calls.NpcCalls(self.fight)

    # A created enemy is remembered by uuid and resource, answered, and listed for the Tome and the leak list.
    def test_creat_enemy(self):
        self.npcs._on_creat_npc(request({"id": 50, "uuid": 20, "level": 5, "camp": 2, "npc_name": "e"}))
        self.assertEqual(self.fight.replies[0], ("c2gs_x", 5, {"errcode": 0}, 7))
        self.assertEqual(self.fight._scene_enemy_ids, {50})
        self.assertEqual(self.fight._npc_info, {20: (50, 4, 2)})
        self.assertEqual(self.fight.tome._curse_ring_enemy_uuids, {20})
        self.assertEqual(REGISTRY.LEAKED_NPCS, {"a": {20}})
        self.assertEqual(self.npcs._fight_scaled_level, 5)

    # A friendly unit is remembered, and the hero itself is not listed as left behind.
    def test_creat_friend(self):
        self.npcs._on_creat_npc(request({"id": 51, "uuid": 1, "camp": 1, "npc_name": "me"}))
        self.npcs._on_creat_npc(request({"id": 52, "uuid": 21, "camp": 1, "npc_name": "pal"}))
        self.assertEqual(self.fight._friendly_npcs, {1: (51, 1, "me"), 21: (52, 1, "pal")})
        self.assertEqual(REGISTRY.LEAKED_NPCS, {"a": {21}})

    # Escort units are rescaled to the highest low enemy level, and again when it rises.
    def test_escort_rescale(self):
        self.npcs._on_creat_npc(request({"id": 60, "uuid": 30, "camp": 1}))
        self.assertIn("deferring rescale", self.fight.lines()[-1])
        self.npcs._on_creat_npc(request({"id": 50, "uuid": 31, "level": 12, "camp": 2}))
        self.fight.scene_sync._push_set_npc_level.assert_called_with(30, 12)
        self.npcs._on_creat_npc(request({"id": 50, "uuid": 32, "level": 9, "camp": 2}))
        self.assertEqual(self.npcs._fight_scaled_level, 12)
        self.npcs._on_creat_npc(request({"id": 60, "uuid": 33, "camp": 1}))
        self.fight.scene_sync._push_set_npc_level.assert_called_with(33, 12)

    # The first sight of an enemy with an intel entry unlocks it and tells the gate; later sights do not.
    def test_enemy_intel(self):
        self.fight.gate = types.SimpleNamespace(archive=mock.Mock())
        STORE.mark_enemy_encountered.return_value = True
        self.npcs._on_creat_npc(request({"id": 70, "uuid": 40, "camp": 2}))
        self.fight.gate.archive.push_enemy_encountered.assert_called_once_with(70)
        STORE.mark_enemy_encountered.return_value = False
        self.npcs._on_creat_npc(request({"id": 70, "uuid": 41, "camp": 2}))
        self.fight.gate.archive.push_enemy_encountered.assert_called_once()

    # Only the first twelve created units are logged for diagnosis.
    def test_creat_diag_limit(self):
        for uuid in range(30, 44):
            self.npcs._on_creat_npc(request({"id": 52, "uuid": uuid, "camp": 1}))
        self.assertEqual(sum("DIAG creat_npc #" in line for line in self.fight.lines()), 12)
        self.assertTrue(any("DIAG creat_npc #12: id=52 uuid=41 level=None camp=1" in line for line in self.fight.lines()))

    # An enemy of a high level does not set the escort level, and a unit with no uuid or resource is not remembered.
    def test_creat_high_level_and_incomplete(self):
        self.npcs._on_creat_npc(request({"id": 50, "uuid": 20, "level": 30, "camp": 2}))
        self.assertIsNone(self.npcs._fight_scaled_level)
        self.npcs._on_creat_npc(request({"id": 50, "camp": 2}))
        self.npcs._on_creat_npc(request({"uuid": 22, "camp": 1}))
        self.assertEqual(self.fight._npc_info, {20: (50, 4, 2)})
        self.assertEqual(self.fight.tome._curse_ring_enemy_uuids, {20})

    # A report that cannot be read is logged and still answered, and a failing intel store is logged on its own.
    def test_creat_failures_logged(self):
        self.npcs._on_creat_npc(request({"id": 50, "uuid": "x", "camp": 1}))
        self.assertEqual(self.fight.replies[0], ("c2gs_x", 5, {"errcode": 0}, 7))
        self.assertTrue(any("c2gs_creat_npc escort-rescale check failed: " in line for line in self.fight.lines()))
        STORE.mark_enemy_encountered.side_effect = RuntimeError("store")
        self.addCleanup(setattr, STORE.mark_enemy_encountered, "side_effect", None)
        self.npcs._on_creat_npc(request({"id": 70, "uuid": 40, "camp": 2}))
        self.assertTrue(any("enemy-intel encounter tracking failed: store" in line for line in self.fight.lines()))

    # An enemy seen for the first time without a live gate session is still marked and logged as unlocked.
    def test_enemy_intel_without_gate(self):
        STORE.mark_enemy_encountered.return_value = True
        self.fight.gate = None
        self.npcs._on_creat_npc(request({"id": 70, "uuid": 40, "camp": 2}))
        self.assertTrue(any("enemy 70 encountered for the first time -- Enemy Intel unlocked" in line for line in self.fight.lines()))

    # A removed unit is forgotten, relayed to the co-op lobby, and a held rejoin is released when its last companion is gone.
    def test_remove_npc(self):
        REGISTRY.LEAKED_NPCS["a"] = {20, 21}
        self.fight._friendly_npcs = {21: (52, 1, "pal")}
        self.fight._appoint_rejoin_wait = {"uuids": {21, 22}, "since": 0.0}
        with mock.patch("time.time", return_value=2.0):
            self.npcs._on_remove_npc(request({"uuid": 21}))
            self.fight.squad._flush_appoint_rejoin.assert_not_called()
            self.npcs._on_remove_npc(request({"uuid": 22}))
        self.assertEqual(REGISTRY.LEAKED_NPCS["a"], {20})
        self.assertEqual(self.fight._friendly_npcs, {})
        COOP.relay_npc_removed.assert_any_call(self.fight, 21)
        self.fight.squad._flush_appoint_rejoin.assert_called_once()
        self.assertIn("2.000s", self.fight.squad._flush_appoint_rejoin.call_args.args[0])

    # The scene NPC status report is answered, and only the first twelve are logged.
    def test_scene_npc_status(self):
        for _ in range(14):
            self.npcs._on_set_scene_npc_status(request({"obj_name": "o", "status": 1}))
        self.assertEqual(len(self.fight.replies), 14)
        self.assertEqual(len(self.fight.lines()), 12)


if __name__ == "__main__":
    unittest.main()
