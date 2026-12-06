# Tests of the wire of a fight connection: cutting packets, decrypting, decoding and closing (fight_connection/fight_wire).

import socket
import struct
import threading
import types
import unittest
from unittest import mock

import support

# The made-up connection data: the fast login is message 649, "c2gs_heartbeat_fs" is noise, and magic 9 is dodge noise.
CONNECTION = support.stub("features.fight_connection.data", FAST_LOGIN_PROTO_ID=649, NOISE_PROTOS={"c2gs_heartbeat_fs"},
                          DODGE_NOISE_MAGICS={9})
# The made-up outbox: the cipher byte of an encrypted packet is 2.
OUTBOX = support.stub("outbox", CRYPTO_RC4=2)
# The made-up protocol unpacker, which hands the packed message back as it is.
SPROTO = support.stub("sproto", unpack=lambda packed: packed)
# The made-up account registry, which is told when the fight leaves it.
REGISTRY = mock.Mock()
# The made-up account registry module, which holds that registry.
ACCOUNT_REGISTRY = support.stub("account_registry", REGISTRY=REGISTRY)
# The made-up account store, which is asked to release the account.
STORE = mock.Mock()
# The made-up account store module, which hands out that store.
ACCOUNT_STORE = support.stub("account_store", get_store=lambda: STORE)
# The made-up co-op lobby, which is told that the fight closed.
LOBBY = support.stub("coop", on_fight_closed=mock.Mock())
# What the real modules are replaced with.
STUBS = {"features.fight_connection.data": CONNECTION, "outbox": OUTBOX, "sproto": SPROTO, "account_registry": ACCOUNT_REGISTRY,
         "account_store": ACCOUNT_STORE, **support.coop_stubs(LOBBY)}
# The module of the class, which is forgotten around the import.
support.forget("features.fight_connection.fight_wire", "core.packets", *STUBS)
with mock.patch("builtins.print"):
    fight_wire = support.import_with("features.fight_connection.fight_wire", STUBS)    # the module under test
support.forget("features.fight_connection.fight_wire", "core.packets")


# Makes a packet as the game sends it: the cipher byte, one more byte, eight bytes of header, the proto id and the message.
def packet(proto_id, message=b"mx", crypto=0):
    return bytes([crypto, 0]) + b"h" * 8 + struct.pack(">Q", proto_id) + message


# A made-up socket that gives its chunks one by one, then what `ending` says: an empty read, or an error.
class FakeSocket:
    # `chunks` are the reads that succeed, `ending` is an exception to raise after them or None for an orderly close.
    def __init__(self, chunks, ending=None):
        self.chunks = list(chunks)    # the reads still to come
        self.ending = ending    # what happens after them
        self.closed = False    # whether the session closed it
        self.timeout = None    # the timeout set on it
        self.shut_down = None    # how it was shut down, if it was

    # Records the timeout.
    def settimeout(self, seconds):
        self.timeout = seconds

    # Gives the next chunk; an empty one or the error when none is left.
    def recv(self, size):
        if self.chunks:
            return self.chunks.pop(0)
        if self.ending is not None:
            raise self.ending
        return b""

    # Records the shutdown, which wakes a reader on a real socket.
    def shutdown(self, how):
        self.shut_down = how

    # Records the close.
    def close(self):
        self.closed = True


# A made-up fight connection with the wire behaviour and the parts it reaches.
class Wire(fight_wire.FightWire):
    # Starts with an empty buffer, a socket with the given reads and nobody logged in.
    def __init__(self, sock):
        self.conn = sock    # the socket
        self.addr = "here"    # the address
        self.recv_buf = b""    # the bytes not yet a packet
        self.lines = []    # the log lines
        self.processed = []    # the payloads that were processed
        self.lost = []    # how the connection ended
        self._rec_delegate = None    # the connection that took this one over
        self.logged_in = True    # whether the login is done
        self.noted = []    # the sizes noted for recovery
        self.rc4_r = None    # the cipher from the game
        self.sp = types.SimpleNamespace(protos={7: ("c2gs_test", "Req"), 649: ("c2gs_fast_login_fs", "Login"), 5: ("c2gs_heartbeat_fs", None)},
                                        decode=lambda req_type, content: {"type": req_type, "content": content})    # the protocol
        self.host = types.SimpleNamespace(_decode_header=lambda bin_: ({"session": 3, "type": 7}, 1))    # the encoder
        self.login = mock.Mock()    # the login
        self.generic = []    # what went to the router
        self._send_lock = threading.Lock()    # the send lock
        self._torn_down = False    # whether it was torn down
        self.account_id = None    # the account
        self.fights = []    # unused made-up room for the tests

    # Records a log line.
    def log(self, text):
        self.lines.append(text)

    # Notes a size for recovery.
    def _rec_note_recv(self, size):
        self.noted.append(size)

    # The silence the connection may keep, as the recovery code answers it: the pre-login time until the login is done.
    def _rec_silence_timeout(self):
        return 120 if self.logged_in else 15

    # Records how the connection ended.
    def _rec_conn_lost(self, conn, orderly):
        self.lost.append((conn, orderly))

    # Records a message for the router.
    def handle_generic(self, proto_name, proto_id, session_id, body):
        self.generic.append((proto_name, proto_id, session_id, body))

    # Records the payload instead of decoding it.
    def process_payload(self, payload):
        self.processed.append(payload)


# A fight connection that decodes for real: the payload method of the class itself.
class RealWire(Wire):
    process_payload = fight_wire.FightWire.process_payload    # the real method of the class under test


# The tests of the loop that reads the socket.
class RunTest(unittest.TestCase):
    # A packet that arrives in two reads is processed once, and an orderly close is told as such.
    def test_orderly_close(self):
        sock = FakeSocket([b"\x00\x03ab", b"c"])
        wire = Wire(sock)
        wire.run()
        self.assertEqual(wire.processed, [b"abc"])
        self.assertEqual(wire.lost, [(sock, True)])
        self.assertEqual(sock.timeout, 120)

    # A timeout, a reset and any other error are logged and reported as a lost connection.
    def test_failures(self):
        for ending, text in ((socket.timeout(), "timed out"), (ConnectionResetError(), "reset"), (RuntimeError("boom"), "error: boom")):
            wire = Wire(FakeSocket([], ending))
            wire.run()
            self.assertEqual(wire.lost[0][1], False)
            self.assertTrue(any(text in line for line in wire.lines))

    # The loop stops when another socket took the session over.
    def test_taken_over(self):
        sock = FakeSocket([b"\x00\x01a", b"\x00\x01b"])
        wire = Wire(sock)
        original = wire._take_packets

        # Swaps the socket after the first call, as a reconnect does.
        def take(conn):
            result = original(conn)
            wire.conn = FakeSocket([])
            return result
        wire._take_packets = take
        wire.run()
        self.assertEqual(wire.processed, [b"a"])
        self.assertEqual(wire.recv_buf, b"\x00\x01b")

    # Whole packets are cut off, a half packet waits, and a swapped socket ends the cutting.
    def test_take_packets(self):
        sock = FakeSocket([])
        wire = Wire(sock)
        wire.recv_buf = b"\x00\x01a\x00\x02bc\x00\x05d"
        self.assertFalse(wire._take_packets(sock))
        self.assertEqual(wire.processed, [b"a", b"bc"])
        self.assertEqual(wire.recv_buf, b"\x00\x05d")
        wire.recv_buf = b"\x00\x01z"
        self.assertTrue(wire._take_packets(FakeSocket([])))
        self.assertEqual(wire.recv_buf, b"\x00\x01z")


# The tests of what a packet goes through.
class PayloadTest(unittest.TestCase):
    # A wire that decodes for real, with a request of proto 7 that carries a message.
    def setUp(self):
        self.wire = RealWire(FakeSocket([]))

    # A request goes to the router with its decoded body, and is logged.
    def test_request_goes_to_the_router(self):
        self.wire.process_payload(packet(7))
        self.assertEqual(self.wire.generic, [("c2gs_test", 7, 3, {"type": "Req", "content": b"x"})])
        self.assertTrue(any("recv proto_id=7 name=c2gs_test session=3" in line for line in self.wire.lines))
        self.assertEqual(self.wire.noted, [len(packet(7))])

    # The fast login goes to the login, not to the router.
    def test_login_request(self):
        self.wire.process_payload(packet(649))
        self.wire.login.handle_fast_login_fs.assert_called_once_with(3, {"type": "Login", "content": b"x"})
        self.assertEqual(self.wire.generic, [])

    # A connection that another took over hands the payload on.
    def test_delegate(self):
        self.wire._rec_delegate = mock.Mock()
        self.wire.process_payload(b"xx")
        self.wire._rec_delegate.process_payload.assert_called_once_with(b"xx")
        self.assertEqual(self.wire.noted, [])

    # Packets that are too short are dropped, the second kind with a log line.
    def test_short_packets(self):
        self.wire.process_payload(b"x")
        self.wire.process_payload(b"xx" + b"short")
        self.assertEqual(self.wire.generic, [])
        self.assertTrue(any("short packet (5B)" in line for line in self.wire.lines))

    # A header that does not decode is logged and the request dropped.
    def test_decode_error(self):
        self.wire.host = types.SimpleNamespace(_decode_header=mock.Mock(side_effect=ValueError("bad")))
        self.wire.process_payload(packet(7))
        self.assertEqual(self.wire.generic, [])
        self.assertTrue(any("decode error: bad" in line for line in self.wire.lines))

    # A body that does not decode is logged, and the request still goes on without a body.
    def test_body_error(self):
        self.wire.sp.decode = mock.Mock(side_effect=ValueError("worse"))
        self.wire.process_payload(packet(7))
        self.assertEqual(self.wire.generic, [("c2gs_test", 7, 3, {})])
        self.assertTrue(any("body decode error for c2gs_test: worse" in line for line in self.wire.lines))

    # A request of a kind that the protocol does not know is named None, and noise requests are not logged.
    def test_unknown_and_noise(self):
        self.wire.process_payload(packet(55))
        self.assertEqual(self.wire.generic[0][0], "c2gs_test")
        self.wire.lines.clear()
        self.wire.host = types.SimpleNamespace(_decode_header=lambda bin_: ({"session": 3, "type": None}, 1))
        self.wire.process_payload(packet(55))
        self.assertEqual(self.wire.generic[1][0], None)
        self.wire.lines.clear()
        self.wire.process_payload(packet(5))
        self.assertEqual(self.wire.lines, [])

    # Dodge reports are not logged either, but a report with a real magic is.
    def test_dodge_noise(self):
        quiet = {"magic_action_list": [{"magic": {"magic_id": 9}}]}
        loud = {"magic_action_list": [{"magic": {"magic_id": 10}}]}
        self.wire._log_request(1, "c2gs_report_magic_action", 3, quiet)
        self.assertEqual(self.wire.lines, [])
        self.wire._log_request(1, "c2gs_report_magic_action", 3, loud)
        self.assertEqual(len(self.wire.lines), 1)

    # A scene call that scripts send every frame is not logged as received; any other scene call is.
    def test_quiet_scene_call(self):
        self.wire.lines.clear()
        self.wire._log_request(616, "c2gs_call_scene", 3, {"method": "set_sync_save_var"})
        self.assertEqual(self.wire.lines, [])
        self.wire._log_request(616, "c2gs_call_scene", 3, {"method": "judge_tp"})
        self.assertEqual(len(self.wire.lines), 1)


# The tests of the closing of the session.
class TeardownTest(unittest.TestCase):
    # A wire with an account that it holds in the store.
    def setUp(self):
        patcher = mock.patch.dict("sys.modules", support.coop_stubs(LOBBY))    # puts the made-up lobby where the closing imports it
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sock = FakeSocket([])
        self.wire = Wire(self.sock)
        self.wire.account_id = "acc"
        self.wire._account_acquired = True
        REGISTRY.reset_mock()
        STORE.reset_mock()
        LOBBY.on_fight_closed.reset_mock()

    # The session tells the lobby, leaves the registry, releases the account and closes the socket, once.
    def test_teardown_once(self):
        self.wire._final_teardown()
        LOBBY.on_fight_closed.assert_called_once_with(self.wire)
        REGISTRY.unregister_fight.assert_called_once_with("acc", self.wire)
        STORE.release.assert_called_once_with("acc")
        self.assertTrue(self.sock.closed)
        self.assertFalse(self.wire._account_acquired)
        self.wire._final_teardown()
        STORE.release.assert_called_once()
        self.assertEqual(sum("closed" in line for line in self.wire.lines), 1)

    # A failing lobby, store or socket does not stop the rest of the closing.
    def test_failures_are_ignored(self):
        LOBBY.on_fight_closed.side_effect = RuntimeError("lobby")
        STORE.release.side_effect = RuntimeError("store")
        self.sock.close = mock.Mock(side_effect=OSError("socket"))
        try:
            self.wire._final_teardown()
        finally:
            LOBBY.on_fight_closed.side_effect = None
            STORE.release.side_effect = None
        REGISTRY.unregister_fight.assert_called_once()
        self.assertTrue(any("closed" in line for line in self.wire.lines))

    # A connection that never logged in only closes the socket.
    def test_no_account(self):
        self.wire.account_id = None
        self.wire._account_acquired = False
        self.wire._final_teardown()
        REGISTRY.unregister_fight.assert_not_called()
        STORE.release.assert_not_called()
        self.assertTrue(self.sock.closed)


if __name__ == "__main__":
    unittest.main()
