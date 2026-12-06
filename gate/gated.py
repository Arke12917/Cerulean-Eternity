#!/usr/bin/env python3
# Gate server session: login, account state, menus and progress.

import socket
import threading
import sys
import argparse

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")

import outbox
import login_session
from login_session import LoginSession
from features.roster import data as roster_data
from schema import build_sproto
from session_collection import CollectionSetup
from session_connection import GateConnection
from session_core import CoreSetup
from session_hub import HubSetup
from session_modes import ModeSetup
from session_stage_kinds import StageKinds
from session_stages import StageSetup


HEARTBEAT_PROTO_ID = 103    # the heartbeat message's number; nothing reads it (on the list of unused things)


# One client connection to the game server. Its features are built in the mix-ins, in the order they need.
class Session(LoginSession, GateConnection, StageKinds, CoreSetup, StageSetup, CollectionSetup, ModeSetup,
              HubSetup, outbox.Outbox):
    # A connection from `addr`, with every feature built for its player.
    def __init__(self, conn, addr: tuple, sp, host, log) -> None:
        self._open_connection(conn, addr, sp, host, log)
        self._build_core()
        self._build_stage_flow()
        self._build_collection()
        self._build_modes()
        self._build_hub()
        self._ready_connection()


# Runs the game server on its own, without the fight server. server.py is how both are run together.
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8888)
    ap.add_argument("--push-roleinfo", action="store_true", help="push gs2c_role_base_info right after login (diagnostic)")
    args = ap.parse_args()
    login_session.PUSH_ROLEINFO = args.push_roleinfo

    sp, host = build_sproto()

    # Writes a log line at once.
    def log(msg) -> None:
        sys.stdout.write(msg + "\n")
        sys.stdout.flush()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((args.host, args.port))
    srv.listen(16)
    log(f"[gate] listening on {args.host}:{args.port}  (raw TCP, not TLS)")
    log(f"[gate] buddy roster: {len(roster_data.CHARACTERS)} buddies loaded from buddy_data.json")

    srv.settimeout(1.0)
    while True:
        try:
            conn, addr = srv.accept()
        except socket.timeout:
            continue
        except KeyboardInterrupt:
            log("[gate] shutting down (Ctrl+C)")
            break
        s = Session(conn, addr, sp, host, log)
        threading.Thread(target=s.run, daemon=True).start()


if __name__ == "__main__":
    main()
