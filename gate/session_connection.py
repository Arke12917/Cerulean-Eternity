# Receiving, answering and closing one game server connection. A mix-in of gated.Session.

import socket
import struct
import threading

import skynet_crypt as crypt
import account_store
import account_registry
from features.coop import data as coop_data
from features.coop import rooms as coop_rooms
import settings
from core import directory, packets, sockets
from core.router import Request, Router
from features.login import rules as login_rules


# The socket side of one connection to the game server.
class GateConnection:
    # The state of a new connection from `addr`, before the player logs in.
    # `sp` and `host` read and write the game's messages.
    def _open_connection(self, conn, addr: tuple, sp, host, log) -> None:
        self.conn = conn                         # the game's socket
        self.addr = addr                         # the game's address, for the log
        self.sp = sp                             # the definitions of the game's messages
        self.host = host                         # reads and writes the messages
        self.log = log                           # writes one log line
        self.recv_buf = b""                      # bytes received that are not yet a whole packet
        self.uuid = 0                            # the player's number, set at login
        self.rc4_w = None                        # encrypts what is sent, once login has agreed a key
        self.rc4_r = None                        # decrypts what is received, once login has agreed a key
        self.logged_in = False                   # set when the login succeeds
        self.account_acquired = False            # the account is held open, so closing must let it go
        self._conn_closed = False                # set when finished, so waiting work stops
        self.server_key = crypt.randomkey()      # the server's half of the login key exchange
        self.account_id = "guest"                # the account's name; "guest" until login
        self.client_channel = None               # the game build, such as "global" or "cn", set at login
        self.router = Router()    # sends each message to the feature that handles it

    # What sending and recovering a dropped connection need, set up once every feature is built.
    def _ready_connection(self) -> None:
        self.fs_addr = settings.FIGHT_ADDRESS    # the fight server address the game is given
        self._send_lock = threading.RLock()      # one packet at a time, as the encryption needs their order
        self._rec_init("gate")

    # This player's fight server connection, or None.
    def _fight_session(self):
        if not self.account_id:
            return None
        account_state = account_registry.REGISTRY.get(self.account_id)
        return account_state.fight_session if account_state else None

    # Gives a message to the feature registered for it; co-op and reconnection are handled apart.
    # Any other message that expects an answer gets "errcode 0", so the game does not wait for it.
    def handle_generic(self, proto_name, proto_id, session_id, body: dict):
        if self.router.dispatch(Request(proto_name, session_id, proto_id, body)):
            return

        if proto_name is None:
            self.log(f"[gate] UNREGISTERED proto_id={proto_id} session={session_id} -- ignored (add it to schema.py)")
            return
        if proto_name in coop_data.HANDLED:
            return coop_rooms.handle(self, proto_name, proto_id, session_id, body)
        if proto_name == "c2gs_reconnect":
            return self._rec_handle_reconnect(proto_name, proto_id, session_id, body)
        if proto_name == "c2gs_recover_done":
            return self._rec_on_recover_done(body)

        self.log(f"[gate] unhandled proto {proto_name} (id={proto_id}) session={session_id} body={body}")
        if session_id is not None and proto_name in self.sp.proto_by_name:
            try:
                self.send_reply(proto_name, session_id, {"errcode": 0}, proto_id)
            except Exception as e:
                self.log(f"[gate] couldn't auto-ack {proto_name}: {e}")

    # Reads one packet and handles its message. After a reconnection, packets go to the session it joined.
    # A packet is an encrypted flag, a compressed flag, then the player's and message's numbers.
    # Both numbers are 8 bytes, and the packed message follows them.
    def process_payload(self, payload):
        if self._rec_delegate is not None:
            return self._rec_delegate.process_payload(payload)
        self._rec_note_recv(len(payload))
        if len(payload) < 2:
            return
        data = packets.decrypt_inner(payload[2:], payload[0], self.rc4_r)
        request = packets.decode_request(self.sp, self.host, data, self.log, "[gate]")
        if request is None:
            return
        proto_id, proto_name, session_id, body = request
        self.log(f"[gate] recv proto_id={proto_id} name={proto_name} session={session_id}")

        if proto_id == login_rules.LOGIN_PROTO_ID or proto_name == "c2gs_login":
            self.handle_login(session_id, body or {})
        else:
            self.handle_generic(proto_name, proto_id, session_id, body or {})

    # Reads the socket until it closes, splitting it into packets (each led by its 2 byte length).
    # It stops at once if a reconnection moved the socket to another session.
    def run(self) -> None:
        self.log(f"[gate] connection from {self.addr}")
        conn = self.conn
        orderly = False
        try:
            while True:
                conn.settimeout(self._rec_silence_timeout())
                chunk = conn.recv(4096)
                if not chunk:
                    orderly = True
                    break
                self.recv_buf += chunk
                taken_over = False
                while len(self.recv_buf) >= 2:
                    plen = struct.unpack(">H", self.recv_buf[0:2])[0]
                    if len(self.recv_buf) < 2 + plen:
                        break
                    if self.conn is not conn:
                        taken_over = True
                        break
                    payload = self.recv_buf[2:2 + plen]
                    self.recv_buf = self.recv_buf[2 + plen:]
                    self.process_payload(payload)
                if taken_over:
                    break
        except socket.timeout:
            self.log(f"[gate] {self.addr} timed out")
        except ConnectionResetError:
            self.log(f"[gate] {self.addr} reset")
        except Exception as e:
            self.log(f"[gate] {self.addr} error: {e}")
        finally:
            (self._rec_delegate or self)._rec_conn_lost(conn, orderly)

    # Ends the session once and for all: leaves chat and co-op, notes the logout, and lets the account go.
    def _final_teardown(self) -> None:
        with self._send_lock:
            if self._torn_down:
                return
            self._torn_down = True
        if self.logged_in:
            account_registry.REGISTRY.unregister_gate(self.account_id, self)
            self.world_chat.leave()
            try:
                coop_rooms.on_logout(self.account_id)
            except Exception as e:
                self.log(f"[gate] coop lobby cleanup failed: {e}")
            try:
                directory.mark_logout(self.account_id)
            except Exception as e:
                self.log(f"[gate] mark_logout failed: {e}")
        if self.account_acquired:
            self.account_acquired = False
            try:
                account_store.get_store().release(self.account_id)
            except Exception as e:
                self.log(f"[gate] account release failed: {e}")
        self._conn_closed = True
        try:
            sockets.close_connection(self.conn)
        except Exception:
            pass
        self.log(f"[gate] {self.addr} closed")
