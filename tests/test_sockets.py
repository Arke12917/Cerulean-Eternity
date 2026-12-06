# Tests of ending a connection from another thread, with real sockets.

import socket
import sys
import threading
import unittest
from unittest import mock

import support  # noqa: F401  (puts the server code on the import path)
from core import sockets
import net_recovery


# Ending a connection while another thread is reading it.
class CloseConnectionTest(unittest.TestCase):
    # Starts a thread reading `server` and returns it with the list where it puts what the read gave.
    def reader(self, server):
        got = []    # what the read returned, or the error that ended it

        # Reads once and keeps what came.
        def read():
            try:
                got.append(server.recv(10))
            except OSError as error:
                got.append(error)

        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        return thread, got

    # The reading thread wakes and the other end sees the end of the stream, even though the close came from another thread.
    # (A plain close left both waiting on Linux: the client saw nothing, and a kicked session's thread lived on.)
    def test_wakes_the_reader_and_ends_the_connection(self):
        client, server = socket.socketpair()
        self.addCleanup(client.close)
        thread, got = self.reader(server)
        thread.join(0.2)    # let it block in the read
        sockets.close_connection(server)
        thread.join(2)
        self.assertFalse(thread.is_alive())
        client.settimeout(2)
        self.assertEqual(client.recv(10), b"")

    # A reset close wakes the reader but sends no orderly end: the client reads a reset (or, for a pair, nothing) instead of b"".
    @unittest.skipIf(sys.platform == "win32", "socketpair on Windows is a loopback pair with another reset behaviour")
    def test_reset_close_wakes_the_reader(self):
        client, server = socket.socketpair()
        self.addCleanup(client.close)
        thread, got = self.reader(server)
        thread.join(0.2)
        sockets.close_connection(server, reset=True)
        thread.join(2)
        self.assertFalse(thread.is_alive())

    # A socket that is already closed is no error.
    def test_already_closed(self):
        client, server = socket.socketpair()
        client.close()
        server.close()
        sockets.close_connection(server)



# A session that only has what the connection recovery needs.
class RecoverableSession(net_recovery.Recoverable):
    # A logged-in session with a recover id, on a made-up connection.
    def __init__(self):
        self._rec_init("gate")
        self.logged_in = True    # recovery only holds a logged-in session
        self._rec_id = 5    # the recover id given at login
        self.conn = mock.Mock()    # the connection
        self.addr = "here"    # the address, for the log
        self.torn_down = False    # whether the session ended

    # Records the log line.
    def log(self, text):
        pass

    # Records that the session ended.
    def _final_teardown(self):
        self.torn_down = True


# What becomes of a session whose connection ended.
class ConnectionLostTest(unittest.TestCase):
    # An orderly end of the stream ends the session at once.
    def test_orderly_close_ends_the_session(self):
        session = RecoverableSession()
        session._rec_conn_lost(session.conn, True)
        self.assertTrue(session.torn_down)

    # A test drop wakes the reader with an orderly end of the stream on Linux, but the session is still held for its client.
    def test_dropped_session_is_held(self):
        session = RecoverableSession()
        session._rec_dropped = True
        session._rec_conn_lost(session.conn, True)
        self.addCleanup(session._rec_timer.cancel)
        self.assertFalse(session.torn_down)
        self.assertTrue(session._rec_detached)
        self.assertFalse(session._rec_dropped)    # a later orderly close ends the session as usual

    # On Linux a failed send takes the connection's reset, so the next read ends plainly. The session is still held.
    def test_failed_send_keeps_the_session_held(self):
        session = RecoverableSession()
        session.conn.sendall.side_effect = ConnectionResetError()
        session._send_frame(b"push", counted=True)
        session._rec_conn_lost(session.conn, True)
        self.addCleanup(session._rec_timer.cancel)
        self.assertFalse(session.torn_down)
        self.assertTrue(session._rec_detached)

    # The same for a frame that is not counted: the error still reaches the caller.
    def test_failed_uncounted_send_is_reported_and_noted(self):
        session = RecoverableSession()
        session.conn.sendall.side_effect = ConnectionResetError()
        with self.assertRaises(OSError):
            session._send_frame(b"login", counted=False)
        self.assertTrue(session._rec_dropped)
