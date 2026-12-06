# The wire of a fight connection: packets are cut off the socket, decrypted and decoded, and the session is closed for good.

from typing import Optional
import socket
import struct

import account_registry
import account_store
from core import packets, scene_router, sockets
from features.fight_connection import data as fight_connection


# The wire behaviour of one fight connection, which the fight session inherits.
class FightWire:
    # Serves the connection: reads packets until the game closes it or it fails, then tells the recovery code how it ended.
    # An orderly close and a lost connection are told apart, as a lost one is held for a reconnect.
    def run(self) -> None:
        self.log(f"[fs] connection from {self.addr}")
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
                if self._take_packets(conn):
                    break
        except socket.timeout:
            self.log(f"[fs] {self.addr} timed out")
        except ConnectionResetError:
            self.log(f"[fs] {self.addr} reset")
        except Exception as e:
            self.log(f"[fs] {self.addr} error: {e}")
        finally:
            (self._rec_delegate or self)._rec_conn_lost(conn, orderly)

    # Cuts whole packets off the receive buffer and processes each; True if another connection took the session over.
    # `conn` is the socket this loop reads, which a reconnect replaces on the session.
    def _take_packets(self, conn) -> bool:
        while len(self.recv_buf) >= 2:
            plen = struct.unpack(">H", self.recv_buf[0:2])[0]
            if len(self.recv_buf) < 2 + plen:
                return False
            if self.conn is not conn:
                return True
            payload = self.recv_buf[2:2 + plen]
            self.recv_buf = self.recv_buf[2 + plen:]
            self.process_payload(payload)
        return False

    # Takes one packet from the game: decrypts it, decodes the request and gives it to the login or to the router.
    # `payload` is the packet without its length prefix; a connection taken over by a recovery hands it to its delegate.
    def process_payload(self, payload):
        if self._rec_delegate is not None:
            return self._rec_delegate.process_payload(payload)
        self._rec_note_recv(len(payload))
        if len(payload) < 2:
            return
        data = packets.decrypt_inner(payload[2:], payload[0], self.rc4_r)
        request = packets.decode_request(self.sp, self.host, data, self.log, "[fs]")
        if request is None:
            return
        proto_id, proto_name, session_id, body = request
        self._log_request(proto_id, proto_name, session_id, body)
        if proto_id == fight_connection.FAST_LOGIN_PROTO_ID or proto_name == "c2gs_fast_login_fs":
            self.login.handle_fast_login_fs(session_id, body or {})
        else:
            self.handle_generic(proto_name, proto_id, session_id, body or {})

    # Logs a received request, except the ones that arrive many times a second and say nothing (the noise lists, the quiet scene calls).
    # `proto_id`, `proto_name`, `session_id` and `body` are what the request decoded to.
    def _log_request(self, proto_id: int, proto_name: str, session_id: Optional[int], body: dict) -> None:
        _skip_recv_log = proto_name in fight_connection.NOISE_PROTOS
        if proto_name == "c2gs_call_scene" and body and body.get("method") in scene_router.QUIET_METHODS:
            _skip_recv_log = True
        if not _skip_recv_log and proto_name == "c2gs_report_magic_action" and body:
            _actions = body.get("magic_action_list") or []
            _real_ids = {a.get("magic", {}).get("magic_id")
                         for a in _actions if a.get("magic", {}).get("magic_id") is not None}
            _skip_recv_log = bool(_real_ids) and _real_ids <= fight_connection.DODGE_NOISE_MAGICS
        if not _skip_recv_log:
            self.log(f"[fs] recv proto_id={proto_id} name={proto_name} session={session_id}")

    # Ends the session for good, once: tells the co-op lobby, leaves the account registry, releases the account and closes.
    def _final_teardown(self) -> None:
        with self._send_lock:
            if self._torn_down:
                return
            self._torn_down = True
        if self.account_id:
            try:
                from features.coop import war as coop_war
                coop_war.on_fight_closed(self)
            except Exception:
                pass
            account_registry.REGISTRY.unregister_fight(self.account_id, self)
        if getattr(self, '_account_acquired', False):
            self._account_acquired = False
            try:
                account_store.get_store().release(self.account_id)
            except Exception:
                pass
        try:
            sockets.close_connection(self.conn)
        except Exception:
            pass
        self.log(f"[fs] {self.addr} closed")
