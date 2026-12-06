#!/usr/bin/env python3
# Game server entry point: the gate and fight listeners in one process.

import os
import sys
import socket
import signal
import threading
import time
import argparse

_ROOT = os.path.dirname(os.path.abspath(__file__))
_GATE_DIR = os.path.join(_ROOT, "gate")
_FIGHT_DIR = os.path.join(_ROOT, "fight")

sys.path.insert(0, _GATE_DIR)
sys.path.insert(0, _FIGHT_DIR)

import gated  # noqa: E402
import fighted  # noqa: E402
import login_session  # noqa: E402
import net_recovery  # noqa: E402
import account_store  # noqa: E402
import settings  # noqa: E402
from core import address_limits  # noqa: E402
from features.roster import data as roster_data  # noqa: E402


# Serves one connection and gives its place under the address limit back when it ends, however it ends.
# `cap` is the listener's ConnectionCap, `host` the client's address and `session` the connection's session.
def _run_counted(cap: address_limits.ConnectionCap, host: str, session) -> None:
    try:
        session.run()
    finally:
        cap.leave(host)


def _serve(name, module, host, port, log):
    sp, sproto_host = module.build_sproto()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(16)
    log(f"[{name}] listening on {host}:{port}")

    srv.settimeout(1.0)
    cap = address_limits.ConnectionCap(address_limits.CONNECTIONS_PER_ADDRESS, settings.UNLIMITED_ADDRESSES)    # connections per address on this listener
    while True:
        try:
            conn, addr = srv.accept()
        except socket.timeout:
            continue
        if not cap.enter(addr[0]):
            if cap.should_log_refusal(addr[0]):
                log(f"[{name}] refused a connection from {addr[0]}: it already holds {cap.limit} connections here")
            conn.close()
            continue
        s = module.Session(conn, addr, sp, sproto_host, log)
        threading.Thread(target=_run_counted, args=(cap, addr[0], s), daemon=True).start()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--gate-port", type=int, default=settings.GATE_PORT)
    ap.add_argument("--fight-port", type=int, default=settings.FIGHT_PORT)
    ap.add_argument("--push-roleinfo", action="store_true",
                     help="push gs2c_role_base_info right after gate login (diagnostic)")
    args = ap.parse_args()
    login_session.PUSH_ROLEINFO = args.push_roleinfo

    def log(msg):
        sys.stdout.write(msg + "\n")
        sys.stdout.flush()

    log(f"[merged] gate buddy roster: {len(roster_data.CHARACTERS)} buddies loaded from buddy_data.json")

    store = account_store.get_store()
    store.start_flusher()
    log(f"[merged] account store: {store.count()} accounts (max {store.max_accounts}), server_id {store.server_id}, max online {account_store.MAX_ONLINE}")

    def _graceful(signum, frame):
        log(f"[merged] signal {signum}: flushing the account store and exiting")
        try:
            store.shutdown()
        finally:
            os._exit(0)
    for _name in ("SIGTERM", "SIGBREAK"):
        if hasattr(signal, _name):
            try:
                signal.signal(getattr(signal, _name), _graceful)
            except (ValueError, OSError):
                pass

    def _ctl_drop_watch():
        path = os.path.join(os.path.dirname(os.path.abspath(account_store.__file__)), "accounts", ".ctl_drop")
        while True:
            time.sleep(0.5)
            if os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
                log(f"[merged] ctl drop: reset {net_recovery.drop_all()} connection(s)")
    threading.Thread(target=_ctl_drop_watch, daemon=True).start()

    gate_thread = threading.Thread(
        target=_serve, args=("gate", gated, args.host, args.gate_port, log), daemon=True)
    fight_thread = threading.Thread(
        target=_serve, args=("fs", fighted, args.host, args.fight_port, log), daemon=True)
    gate_thread.start()
    fight_thread.start()

    try:
        while gate_thread.is_alive() or fight_thread.is_alive():
            gate_thread.join(timeout=1.0)
            fight_thread.join(timeout=1.0)
    except KeyboardInterrupt:
        log("[merged] shutting down (Ctrl+C)")
    finally:
        store.shutdown()
        log("[merged] account store flushed")


if __name__ == "__main__":
    main()
