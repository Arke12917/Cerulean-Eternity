# Reconnection: lets a dropped client resume its session on a new socket.

import collections
import itertools
import os
import random
import struct
import threading
import time
from typing import Optional

from core import address_limits, sockets

# How long a session that lost its connection waits for its client to come back, 120 seconds as the user asked.
# The environment variable BEACON_REC_GRACE changes it for tests.
GRACE_SECONDS = float(os.environ.get("BEACON_REC_GRACE", "120"))
# The most bytes of sent frames kept for each session, 16 MiB, since the login pushes are most of them; older frames go first.
CACHE_MAX_BYTES = 16 * 1024 * 1024
# The error code of a reconnect that is refused: the session is unknown, ended or replaced, or its streams no longer match.
ERR_NOT_RECOVERABLE = 90011

# Guards the two tables below.
_lock = threading.Lock()
# (kind, recover session id) -> the session, for every session that can still be recovered.
_sessions: dict = {}
# (kind, recover session id) -> (why, when) of the last 200 sessions that ended, so a refused reconnect can say what happened.
_ended = collections.OrderedDict()


# A new random recover session id for `session` of the kind `kind`, one that no live session of that kind has.
def _allocate(kind: str, session) -> int:
    with _lock:
        while True:
            rid = random.randint(1, 0x7FFFFFFF)
            if (kind, rid) not in _sessions:
                break
        _sessions[(kind, rid)] = session
    return rid


# Forgets the recover session id `rid` of the kind `kind`; with a `reason` it is remembered in `_ended` for a while.
def _release(kind: str, rid: int, reason: Optional[str] = None) -> None:
    if rid:
        with _lock:
            _sessions.pop((kind, rid), None)
            if reason:
                _ended[(kind, rid)] = (reason, time.time())
                while len(_ended) > 200:
                    _ended.popitem(last=False)


# The sentence that says why no session has the id `rid`: it ended a moment ago, or this server run never issued it.
def _why_unknown(kind: str, rid: int) -> str:
    with _lock:
        e = _ended.get((kind, rid))
    if e:
        return f"that session ended {time.time() - e[1]:.1f} s ago: {e[0]}"
    return "no such session was ever issued by this server run (the server was restarted since that login?)"


# The session with the recover id `rid` of the kind `kind`, or None.
def _lookup(kind: str, rid: int):
    with _lock:
        return _sessions.get((kind, rid))


# Resets the connection of every session that is live, to test recovery; gives how many were dropped.
def drop_all() -> int:
    with _lock:
        sessions = list(_sessions.values())
    n = 0
    for s in sessions:
        conn = s.conn
        if s._rec_detached or s._rec_dead or conn is None:
            continue
        try:
            s._rec_dropped = True    # the reading thread wakes with an end of stream, which must still count as a lost connection
            sockets.close_connection(conn, reset=True)
            n += 1
        except OSError:
            pass
    return n


# How many sessions are held after losing their connection.
def held_count():
    with _lock:
        return sum(1 for s in _sessions.values() if s._rec_detached)


# Mixin that gives a session reconnect support.
class Recoverable:
    logged_in = False    # whether the login is done; each session class sets it, and the recovery code reads it

    # Sets the recovery state of a session of the kind `kind`, "gate" or "fs", before its first packet.
    def _rec_init(self, kind: str) -> None:
        self._rec_kind = kind    # "gate" or "fs", which keeps the ids of the two servers apart
        self._rec_id = 0    # the recover session id given at login, 0 before
        self._rec_recv = 0    # the bytes of the client's stream received since login
        self._rec_sent = 0    # the bytes of framed packets sent since login
        self._rec_cache = collections.deque()    # (offset in the stream, frame) of the frames sent last, oldest first
        self._rec_cache_bytes = 0    # the bytes in the cache
        self._rec_detached = False    # True while the connection is lost and the session waits for its client
        self._rec_dead = False    # True once the session has ended
        self._rec_dropped = False    # True once the connection broke abnormally, so that its later end of stream is not taken as orderly
        self._rec_timer: Optional[threading.Timer] = None    # the timer of the grace period, while the session is held
        self._rec_delegate = None    # the held session that this one took over, which now handles its packets
        self._torn_down = False    # True once the session's final teardown has run
        self._rec_lag = 0    # the bytes the client consumed without counting them, added to what it reports
        self._rec_last_frame = 0    # the size of the frame received last, taken back when a reconnect arrives in place
        if not hasattr(self, "_send_lock"):
            self._send_lock = threading.RLock()    # serialises sends with the recovery state

    # Gives the session a new recover id and restarts its byte counts and its cache of sent frames.
    def _rec_allocate(self) -> int:
        _release(self._rec_kind, self._rec_id)
        with self._send_lock:
            self._rec_recv = 0
            self._rec_sent = 0
            self._rec_cache.clear()
            self._rec_cache_bytes = 0
        self._rec_id = _allocate(self._rec_kind, self)
        return self._rec_id

    # Sends `payload` with its length in front.
    # A counted frame also goes into the cache and the sent byte count, so it can be sent again after a reconnect.
    # While the session is held nothing is sent, and a failed send of a counted frame is ignored.
    # A failed send is noted: on Linux it takes the connection's reset, and the next read then ends as a plain end of stream.
    def _send_frame(self, payload: bytes, counted: bool = False) -> None:
        frame = struct.pack(">I", len(payload)) + payload
        with self._send_lock:
            if not counted:
                if not self._rec_detached:
                    self._send_noting_failure(frame)
                return
            self._rec_cache.append((self._rec_sent, frame))
            self._rec_sent += len(frame)
            self._rec_cache_bytes += len(frame)
            while self._rec_cache_bytes > CACHE_MAX_BYTES and len(self._rec_cache) > 1:
                _off, old = self._rec_cache.popleft()
                self._rec_cache_bytes -= len(old)
            if self._rec_detached:
                return
            try:
                self._send_noting_failure(frame)
            except OSError:
                pass

    # Sends `frame`; if the connection refuses it, notes that the connection broke abnormally and passes the error on.
    def _send_noting_failure(self, frame: bytes) -> None:
        try:
            self.conn.sendall(frame)
        except OSError:
            self._rec_dropped = True
            raise

    # Counts a received frame of `payload_len` bytes, but only once the session is logged in.
    def _rec_note_recv(self, payload_len: int) -> None:
        self._rec_last_frame = 2 + payload_len
        if self.logged_in:
            self._rec_recv += 2 + payload_len

    # Handles the loss of the connection `conn`: a session that lost it abnormally while logged in is held for the grace period.
    # One that the client closed in an orderly way, or that was not logged in, ends at once.
    def _rec_conn_lost(self, conn, orderly: bool) -> None:
        orderly = orderly and not self._rec_dropped
        self._rec_dropped = False
        try:
            conn.close()
        except Exception:
            pass
        with self._send_lock:
            if self._rec_dead:
                return
            if self.conn is not conn:
                return
            hold = self.logged_in and self._rec_id and not orderly
            if hold:
                self._rec_detached = True
                self._rec_timer = threading.Timer(GRACE_SECONDS, self._rec_grace_expired)
                self._rec_timer.daemon = True
                self._rec_timer.start()
        if hold:
            self.log(f"[{self._rec_kind}] {self.addr} connection lost: holding the session for {GRACE_SECONDS:g} s "
                     f"(recover_session {self._rec_id}, {self._rec_sent} B sent, {self._rec_recv} B received)")
        else:
            if orderly and self.logged_in:
                self.log(f"[{self._rec_kind}] {self.addr} closed by the client: session ended (an orderly close is not held)")
            self._rec_teardown("closed by the client" if orderly else "connection lost, not logged in")

    # Ends the held session when its grace period is over without a reconnect.
    def _rec_grace_expired(self) -> None:
        with self._send_lock:
            if self._rec_dead or not self._rec_detached:
                return
        self.log(f"[{self._rec_kind}] {self.addr} grace period over ({GRACE_SECONDS:g} s without a reconnect): closing the session")
        self._rec_teardown("grace period over")

    # Ends the session for good once: stops its timer, forgets its recover id and tears it down.
    def _rec_teardown(self, reason: str = "") -> None:
        with self._send_lock:
            if self._rec_dead:
                return
            self._rec_dead = True
            if self._rec_timer is not None:
                self._rec_timer.cancel()
                self._rec_timer = None
            self._rec_detached = False
        _release(self._rec_kind, self._rec_id, reason or "ended")
        self._final_teardown()

    # Ends the session at once for `reason`, as a fresh login of the same account does.
    def _rec_kick(self, reason: str) -> None:
        self.log(f"[{self._rec_kind}] {self.addr} session ended: {reason}")
        self._rec_teardown(reason)

    # Where in the cache the frames start that a client which received `client_recv` bytes is missing, or None.
    # None means the byte counts cannot be matched to a frame.
    def _rec_resume_index(self, client_recv):
        client_recv += self._rec_lag
        if client_recv > self._rec_sent or client_recv < 0:
            return None
        if client_recv == self._rec_sent:
            return len(self._rec_cache)
        for i, (off, _fr) in enumerate(self._rec_cache):
            if off == client_recv:
                return i
        return None

    # Answers a reconnect with the not recoverable error, so that the client logs in again.
    def _rec_refuse(self, proto_name: str, proto_id: int, session_id: int, why: str) -> None:
        self.log(f"[{self._rec_kind}] {proto_name} refused ({why}): the client will log in again")
        if session_id is not None:
            packed = self.host.gen_response(proto_name, session_id, {"errcode": ERR_NOT_RECOVERABLE, "server_recv_num": 0})
            self.send_packet(packed, proto_id, plain=True)

    # Answers a reconnect of a new socket: the held session takes over the socket and sends the frames the client missed.
    # The new session object then hands its packets to the old one.
    # A reconnect on a live logged in socket is answered in place, and an unknown or ended session is refused.
    def _rec_handle_reconnect(self, proto_name, proto_id, session_id, body: dict):
        rid = int(body.get("recover_session") or 0)
        client_recv = int(body.get("client_recv_num") or 0)
        self.log(f"[{self._rec_kind}] {proto_name} client_recv_num={client_recv} recover_num={body.get('recover_num')} recover_session={rid}")
        old = _lookup(self._rec_kind, rid) if rid else None
        self.log(f"[{self._rec_kind}] reconnect received on {self.addr}: this connection is {'a logged-in session' if self.logged_in else 'new'}, "
                 f"session lookup -> {'none' if old is None else ('this very session' if old is self else ('ended' if old._rec_dead else 'held' if old._rec_detached else 'live, on ' + str(old.addr)))}")
        if old is self and self.logged_in and not self._rec_dead:
            return self._rec_resume_in_place(proto_name, proto_id, session_id, client_recv)
        if old is None or old is self or old._rec_dead:
            return self._rec_refuse(proto_name, proto_id, session_id, _why_unknown(self._rec_kind, rid) if old is None else "session already ended")
        with old._send_lock:
            if old._rec_dead:
                return self._rec_refuse(proto_name, proto_id, session_id, "session ended")
            start = old._rec_resume_index(client_recv)
            if start is None:
                return self._rec_refuse(proto_name, proto_id, session_id,
                                        f"cannot match the streams (server sent {old._rec_sent} B, client received {client_recv} B)")
            old_conn = old.conn
            old.conn = self.conn
            old.addr = self.addr
            old._rec_detached = False
            if old._rec_timer is not None:
                old._rec_timer.cancel()
                old._rec_timer = None
            packed = old.host.gen_response(proto_name, session_id, {"errcode": 0, "server_recv_num": old._rec_recv})
            old.send_packet(packed, proto_id, plain=True)
            resend = list(itertools.islice(old._rec_cache, start, None))
            for _off, frame in resend:
                old.conn.sendall(frame)
            self._rec_delegate = old
            sent_now, recv_now = old._rec_sent, old._rec_recv
        try:
            if old_conn is not self.conn:
                sockets.close_connection(old_conn)
        except Exception:
            pass
        self.log(f"[{self._rec_kind}] session {rid} resumed from {self.addr}: server received {recv_now} B, re-sent {len(resend)} frame(s) "
                 f"({sent_now - client_recv} B); the client re-sends its own tail")

    # How long the connection may stay silent: the short pre-login time until the game has logged in, or the socket has taken over a held session.
    # A reconnecting socket never logs in itself: it hands its packets to the session it took over, which makes it as good as logged in.
    def _rec_silence_timeout(self) -> int:
        if self.logged_in or self._rec_delegate is not None:
            return address_limits.LOGGED_IN_TIMEOUT
        return address_limits.PRE_LOGIN_TIMEOUT

    # Answers a reconnect on the same live socket: nothing is sent again.
    # The bytes that the client consumed without counting are added to the lag, so later counts still match.
    def _rec_resume_in_place(self, proto_name: str, proto_id: int, session_id: int, client_recv: int):
        with self._send_lock:
            self._rec_recv -= self._rec_last_frame
            real_recv = client_recv + self._rec_lag
            if real_recv > self._rec_sent or real_recv < 0:
                self._rec_recv += self._rec_last_frame
                return self._rec_refuse(proto_name, proto_id, session_id,
                                        f"cannot match the streams (server sent {self._rec_sent} B, client reported {client_recv} B)")
            gap = self._rec_sent - real_recv
            self._rec_lag += gap
            packed = self.host.gen_response(proto_name, session_id, {"errcode": 0, "server_recv_num": self._rec_recv})
            self.send_packet(packed, proto_id, plain=True)
            recv_now, lag_now = self._rec_recv, self._rec_lag
        self.log(f"[{self._rec_kind}] reconnect answered in place on the live socket {self.addr}: server received {recv_now} B, nothing re-sent "
                 f"(the client consumed {gap} B it did not count; total lag {lag_now} B)")

    # Answers that the client has sent its tail: the matching recover done push, and a log line.
    def _rec_on_recover_done(self, body: dict) -> None:
        name = "gs2c_recover_fs_done" if self._rec_kind == "fs" else "gs2c_recover_done"
        try:
            self.push(name, {"recover_num": int(body.get("recover_num") or 0)})
        except Exception as e:
            self.log(f"[{self._rec_kind}] {name} push failed: {e}")
        self.log(f"[{self._rec_kind}] recovery complete (recover_num={body.get('recover_num')})")
