# Tests of the Joint Operations lobby requests (features/coop/rooms.py): rooms, invitations, matching and the start of the war.

import os
import sys
import types
import unittest
from unittest import mock

import support
import account_registry  # noqa: E402 (found once support has set the import paths)

ACCOUNTS = ("a", "b", "c", "d")    # the four made-up players
UUIDS = {name: 100 + number for number, name in enumerate(ACCOUNTS)}    # the uuid of each player
BY_UUID = {uuid: name for name, uuid in UUIDS.items()}    # the player of each uuid
LEVELS = {"a": 30, "b": 30, "c": 30, "d": 5}    # the Seer level of each player; d is too low for a room that asks for 10
FRIENDS = {"a": [UUIDS["b"], UUIDS["c"]]}    # the friends of a, by uuid, whom an invitation to all friends goes to


# Stands in for the account store, which knows the uuid of each player and the friends of a.
class Store:
    # The uuid of the account, or None.
    def uuid_of(self, account):
        return UUIDS.get(account)

    # The account of the uuid, or None.
    def name_of(self, uuid):
        return BY_UUID.get(uuid)

    # The loaded account, whose profile has the friend list.
    def try_get(self, account):
        return types.SimpleNamespace(profile={"friend_list": {uuid: {} for uuid in FRIENDS.get(account, [])}})


STORE = Store()    # the made-up account store
ACCOUNT_STORE = support.stub("account_store", get_store=lambda: STORE)    # its module
STATE = support.stub("state_store", list_owned_buddy_ids=lambda account: [1000 + UUIDS[account]], get_instance=lambda account, instance: None)    # a character each
DIRECTORY = support.stub("core.directory", display_name=lambda account: "Name " + account, account_by_uuid=BY_UUID.get)    # the names and uuids
SEER = support.stub("seer", load=lambda account: {"lv": LEVELS[account]}, MAX_LEVEL=60)    # the made-up Seer levels
STUBS = {"account_store": ACCOUNT_STORE, "state_store": STATE, "core.directory": DIRECTORY}    # what the lobby imports when it is loaded
support.forget("core.directory", "features.coop.rooms")
rooms = support.import_with("features.coop.rooms", STUBS)    # the lobby under test
support.forget("core.directory", "features.coop.rooms")
WARS = rooms.war.WARS    # the wars that the lobby starts


# The patches that make the lobby find the made-up Seer data, which it imports when it needs a level.
def seer_patches():
    import features.seer_level as package
    return [mock.patch.dict(sys.modules, {"features.seer_level.seer": SEER}), mock.patch.object(package, "seer", SEER, create=True)]


# Stands in for the connection of one player: it records what the server sends to the player.
class Gate(support.RecordingPlayer):
    # Is online as `account`, with answers that are recorded as ("reply", (request name, body)).
    def __init__(self, account):
        super().__init__(account)
        self.fs_addr = "fight-" + account    # the fight server address that the war start sends
        self.host = types.SimpleNamespace(gen_response=lambda name, session_id, body: (name, body))    # the answer is the name and body
        self.roster = types.SimpleNamespace(card=lambda buddy: {"buddy": buddy})    # the card of a character

    # Records the answer that the lobby sends.
    def send_packet(self, packed, proto_id):
        self.events.append(("reply", packed))

    # The bodies of the pushes of one name that this player received.
    def pushes(self, name):
        return [detail for kind, detail in self.events if kind == name]

    # The error codes of the answers, in order.
    def errors(self):
        return [detail[1]["errcode"] for kind, detail in self.events if kind == "reply"]


# The lobby requests, with four players online.
class LobbyTest(unittest.TestCase):
    # Puts every player online and the lobby in its empty state.
    def setUp(self):
        self.gates = {name: Gate(name) for name in ACCOUNTS}    # the connection of each player
        for name, gate in self.gates.items():
            account_registry.REGISTRY.register_gate(name, gate)
            self.addCleanup(account_registry.REGISTRY.unregister_gate, name, gate)
        for table in (rooms._rooms, rooms._room_of, rooms._invites, rooms._queue, WARS):
            table.clear()
            self.addCleanup(table.clear)
        for patch in seer_patches():
            patch.start()
            self.addCleanup(patch.stop)

    # Sends the request `proto` of the player `name`.
    def ask(self, name, proto, **body):
        rooms.handle(self.gates[name], proto, 1, 5, body)

    # The room of the player `name`, or None.
    def room(self, name):
        return rooms._rooms.get(rooms._room_of.get(name))

    # Makes a room led by the player `name`, with the extra request fields `body`.
    def make_room(self, name, **body):
        self.ask(name, "c2gs_create_room", epi_id=20030101, **body)
        return self.room(name)

    # Puts `joiners` into the room of `name` by invitation.
    def fill(self, name, *joiners):
        for joiner in joiners:
            self.ask(name, "c2gs_invite_player", invite_type=0, uuid=UUIDS[joiner])
            invite = self.gates[joiner].pushes("gs2c_invite_message")[-1]
            self.ask(joiner, "c2gs_invite_accept", id=invite["id"])

    # A new room tells its captain about it and can be asked for by its number.
    def test_create_room(self):
        room = self.make_room("a")
        self.assertEqual(self.gates["a"].errors(), [0])
        info = self.gates["a"].first("gs2c_roominfo")
        self.assertEqual((info["epi_id"], info["match"], [(p["uuid"], p["pos"]) for p in info["playerlist"]]), (20030101, 0, [(UUIDS["a"], 1)]))
        self.ask("a", "c2gs_getroomid")
        self.assertEqual(self.gates["a"].events[-1][1][1], {"errcode": 0, "room_id": room.id})

    # An invitation reaches the invited player, and accepting it puts the player into the room and tells the others.
    def test_invite_and_accept(self):
        room = self.make_room("a")
        self.ask("a", "c2gs_invite_player", invite_type=0, uuid=UUIDS["b"])
        self.assertEqual(self.gates["a"].events[-1][1][1], {"errcode": 0, "uuidlist": [UUIDS["b"]]})
        invite = self.gates["b"].first("gs2c_invite_message")
        self.assertEqual((invite["player_name"], invite["room_id"]), ("Name a", room.id))
        self.ask("b", "c2gs_invite_accept", id=invite["id"])
        self.assertEqual(self.gates["b"].errors(), [0])
        self.assertEqual(len(self.gates["b"].first("gs2c_roominfo")["playerlist"]), 2)
        self.assertEqual(self.gates["a"].first("gs2c_player_roomadd")["playerdata"]["uuid"], UUIDS["b"])
        self.assertEqual(self.room("b"), room)

    # An invitation to all friends goes to every friend that is online, and none to a player who has no room to invite to.
    def test_invite_all(self):
        self.ask("a", "c2gs_invite_player", invite_type=1)
        self.assertEqual(self.gates["a"].errors(), [rooms.ERR_NO_ROOM])
        self.make_room("a")
        self.ask("a", "c2gs_invite_player", invite_type=1)
        self.assertEqual(self.gates["a"].events[-1][1][1], {"errcode": 0, "uuidlist": [UUIDS["b"], UUIDS["c"]]})

    # A full room and a target already in a room refuse an invitation.
    def test_invite_refused(self):
        self.make_room("a")
        self.make_room("d")
        self.ask("a", "c2gs_invite_player", invite_type=0, uuid=UUIDS["d"])
        self.assertEqual(self.gates["a"].events[-1][1][1]["errcode"], rooms.ERR_BAD_TARGET)
        self.fill("a", "b", "c")
        self.ask("a", "c2gs_invite_player", invite_type=0, uuid=UUIDS["d"])
        self.assertEqual(self.gates["a"].events[-1][1][1], {"errcode": rooms.ERR_ROOM_FULL, "uuidlist": []})

    # An unknown invitation, and one that was made for another player, are refused.
    def test_accept_refused(self):
        self.make_room("a")
        self.ask("b", "c2gs_invite_accept", id=999)
        self.ask("a", "c2gs_invite_player", invite_type=0, uuid=UUIDS["b"])
        self.ask("c", "c2gs_invite_accept", id=self.gates["b"].first("gs2c_invite_message")["id"])
        self.assertEqual((self.gates["b"].errors(), self.gates["c"].errors()), ([rooms.ERR_BAD_INVITE], [rooms.ERR_BAD_INVITE]))

    # A member changes its state or character, which resets it to not ready, and only the captain changes the room's settings.
    def test_change_roomstate(self):
        room = self.make_room("a")
        self.fill("a", "b")
        self.ask("b", "c2gs_change_roomstate", change_key=1, change_val=2)
        self.assertEqual(rooms._member(room, "b").state, 2)
        self.assertEqual(self.gates["a"].pushes("gs2c_change_room")[-1], {"change_key": 1, "change_val": 2, "uuid": UUIDS["b"]})
        self.ask("b", "c2gs_change_roomstate", change_key=2, change_val=1007)
        self.assertEqual((rooms._member(room, "b").buddy_id, rooms._member(room, "b").state), (1007, 0))
        self.ask("b", "c2gs_change_roomstate", change_key=3, change_val=1)
        self.ask("b", "c2gs_change_roomstate", change_key=90, change_val=2)
        self.assertEqual((room.auto_match, room.difficulty), (0, 1))
        self.ask("a", "c2gs_change_roomstate", change_key=3, change_val=1)
        self.ask("a", "c2gs_change_roomstate", change_key=90, change_val=2)
        self.assertEqual((room.auto_match, room.difficulty), (1, 2))
        self.ask("c", "c2gs_change_roomstate", change_key=1, change_val=1)
        self.assertEqual(self.gates["c"].errors(), [rooms.ERR_NO_ROOM])

    # Only the captain removes a member or hands the room over, and only to a member.
    def test_kick_and_transfer(self):
        room = self.make_room("a")
        self.fill("a", "b")
        self.ask("b", "c2gs_kickout_player", uuid=UUIDS["a"])
        self.ask("a", "c2gs_kickout_player", uuid=UUIDS["c"])
        self.ask("a", "c2gs_room_transfer_capatin", uuid=UUIDS["a"])
        self.assertEqual(self.gates["b"].errors()[-1:] + self.gates["a"].errors()[-2:], [rooms.ERR_NOT_CAPTAIN] * 3)
        self.ask("a", "c2gs_room_transfer_capatin", uuid=UUIDS["b"])
        self.assertEqual(room.captain, "b")
        self.ask("b", "c2gs_kickout_player", uuid=UUIDS["a"])
        self.assertEqual(self.gates["a"].first("gs2c_system_leaveroom"), {"leave_type": 0})
        self.assertEqual((self.room("a"), len(room.members)), (None, 1))

    # When the captain leaves, the next member leads; when the last member leaves, the room is gone.
    def test_leave(self):
        room = self.make_room("a")
        self.fill("a", "b")
        self.ask("a", "c2gs_leave_room")
        self.assertEqual(room.captain, "b")
        self.assertEqual(self.gates["b"].first("gs2c_room_change_capatin")["new_capatin_uuid"], UUIDS["b"])
        self.ask("b", "c2gs_leave_room")
        self.assertEqual(rooms._rooms, {})

    # A player who asks for a match waits; the next one is put with them in a room that is open for matching.
    def test_match_two_players(self):
        self.ask("a", "c2gs_join_match", epi_id=20030101)
        self.assertEqual((rooms._queue, rooms._rooms), ({20030101: ["a"]}, {}))
        self.ask("b", "c2gs_join_match", epi_id=20030101)
        room = self.room("a")
        self.assertEqual((room, self.room("b"), room.auto_match, room.captain), (self.room("b"), room, 1, "a"))
        self.ask("a", "c2gs_quit_match")
        self.assertEqual(self.gates["a"].errors()[-1], 0)

    # A room that asks for a Seer level takes quick matching players of that level, and a player below it waits in the queue.
    def test_match_minimum_level(self):
        room = self.make_room("c", auto_match=1, limit_lv=10)
        self.ask("d", "c2gs_join_match", epi_id=20030101)
        self.assertEqual((len(room.members), rooms._queue), (1, {20030101: ["d"]}))
        self.ask("b", "c2gs_join_match", epi_id=20030101)
        self.assertEqual([m.account_id for m in room.members], ["c", "b"])

    # The war starts for the captain when every member is ready: each member is sent to the fight server and the room closes.
    def test_start_war(self):
        room = self.make_room("a")
        self.fill("a", "b")
        self.ask("b", "c2gs_joinwar_room")
        self.ask("a", "c2gs_joinwar_room")
        self.assertEqual((self.gates["b"].errors()[-1], self.gates["a"].errors()[-1]), (rooms.ERR_NOT_CAPTAIN, rooms.ERR_NOT_READY))
        for name in ("a", "b"):
            self.ask(name, "c2gs_change_roomstate", change_key=1, change_val=2)
        self.ask("a", "c2gs_joinwar_room")
        self.assertEqual(self.gates["a"].errors()[-1], 0)
        entered = {name: self.gates[name].first("gs2c_enterwar_room") for name in ("a", "b")}
        self.assertEqual([(e["hero_uuid"], e["fs_addr"], e["fs_token"]) for e in entered.values()],
                         [(UUIDS["a"], "fight-a", "host"), (UUIDS["b"], "fight-b", "guest")])
        self.assertEqual(entered["a"]["random_seed"], entered["b"]["random_seed"])
        self.assertEqual((WARS["a"]["host"], WARS["a"]["partners"], WARS["b"]["partners"], WARS["b"]["host_acct"]), (True, ["b"], ["a"], "a"))
        self.assertEqual((rooms._rooms, rooms._room_of), ({}, {}))
        self.assertIsNone(self.room("a"))
        self.assertEqual(room.members[0].account_id, "a")

    # The opt-in file is in the gate folder, and an account is on when the file lists it or lists "all".
    def test_enabled_for(self):
        path = os.path.normpath(rooms.CONFIG_PATH)
        self.assertEqual(path.split(os.sep)[-2:], ["gate", "coop_trace.json"])
        for config, expected in (({"accounts": ["a"]}, (True, False)), ({"all": True}, (True, True)), ({}, (False, False))):
            with mock.patch.object(rooms.gamedata, "read_json", return_value=config):
                self.assertEqual((rooms.enabled_for("a"), rooms.enabled_for("b")), expected)
        with mock.patch.object(rooms.gamedata, "read_json", side_effect=OSError):
            self.assertFalse(rooms.enabled_for("a"))

    # A request that the lobby does not know is answered with success, and logging out leaves the room and the queue.
    def test_unknown_and_logout(self):
        self.ask("a", "c2gs_match_stress_join")
        self.assertEqual(self.gates["a"].errors(), [0])
        self.make_room("a")
        self.ask("b", "c2gs_join_match", epi_id=20030102)
        WARS["a"] = {}
        rooms.on_logout("a")
        rooms.on_logout("b")
        self.assertEqual((rooms._rooms, WARS, rooms._queue), ({}, {}, {20030102: []}))


if __name__ == "__main__":
    unittest.main()
