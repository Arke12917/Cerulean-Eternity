# Starts the shared stage on every client at the same moment, and relays the players' positions.

from typing import TYPE_CHECKING
import threading
import time

from features.coop.data import BUILD_TIMEOUT, HOLD_TIMEOUT
from features.coop import enemies, ghosts, war

if TYPE_CHECKING:
    from fighted import Session as FightSession


# Passes the position of the player `fs` on to its partners: the ghost is shown, moved smoothly or teleported when far.
def relay_pos(fs, args: tuple) -> None:
    w = war.WARS.get(fs.account_id)
    if not w or not w["partners"]:
        return
    a = list(args)
    x, y, z, d = [float(v) for v in a[:4]]
    hero = ghosts.active_buddy(fs) or (int(a[5]) if len(a) > 5 and a[5] else int(w["buddy"] or 0))
    partners = war.partners(fs.account_id)
    if not partners:
        return
    fs._coop_self = (x, y, z, d, hero)
    if _waiting(fs):
        _hold_step(fs)
    if not war.coop_state(fs).get("ready"):
        return
    for p in partners:
        pst = war.coop_state(p)
        pu = war.puppet(p, fs.account_id)
        pu["pos"] = (x, y, z, d)
        if not (pst.get("ready") or pst.get("built")):
            continue
        if ghosts.show_hero(fs, p, w, hero, (x, y, z, d)):
            pu["cmd"] = (x, z)
            continue
        if pu.get("uuid") is None:
            continue
        if time.time() - pu["born"] < 1.2:
            pu["cmd"] = None
            continue
        last = pu.get("cmd")
        pu["cmd"] = (x, z)
        if last is None or (x - last[0]) ** 2 + (z - last[1]) ** 2 > 16.0:
            war.rpc(p, "coop_teleport", pu["uuid"], x, y, z, d)
        else:
            war.rpc(p, "move_to_pos", pu["uuid"], {"x": x, "y": y, "z": z})


# Guards the synced start, which several connections drive.
_hold_lock = threading.RLock()


# The fight sessions of the war of `fs` with `fs` first, or None when a partner is not in the stage.
def _party(fs):
    w = war.WARS.get(fs.account_id) or {}
    live = war.partners(fs.account_id)
    return [fs] + live if len(live) == len(w.get("partners") or ()) else None


# Whether the client `p` is held at the start and has not been let go yet.
def _waiting(p: "FightSession") -> bool:
    st = war.coop_state(p)
    return bool(st.get("held") and not st.get("go"))


# Lets the clients in `members` that are waiting start, for the reason `why`.
def _go(members: list, why: str) -> None:
    for p in members:
        if _waiting(p):
            war.coop_state(p)["go"] = True
            war.rpc(p, "coop_go")
            p.log(f"[coop] synced start: {p.account_id} starts ({why})")


# Calls `fn` after `seconds` on a daemon timer.
def _later(seconds, fn) -> None:
    t = threading.Timer(seconds, fn)
    t.daemon = True
    t.start()


# Holds the client `fs` at the start until all are there, and lets it go alone when it has no partner or when time runs out.
def relay_hold(fs) -> None:
    with _hold_lock:
        st = war.coop_state(fs)
        st["held"], st["go"] = True, False
        w = war.WARS.get(fs.account_id)
        if not w or not w.get("partners"):
            _go([fs], "no partner")
            return
        fs.log(f"[coop] synced start: {fs.account_id} is waiting")

        # Lets the member start alone when a partner did not arrive in time.
        def expired() -> None:
            with _hold_lock:
                if getattr(fs, "_coop", None) is st and _waiting(fs) and not st.get("built"):
                    _go([fs] + [p for p in war.partners(fs.account_id) if _waiting(p)], "a partner did not arrive in time")
        _later(HOLD_TIMEOUT, expired)
        _hold_step(fs)


# When every member waits and has sent a position: makes the ghosts and the enemy copies for all, and sends each its list.
def _hold_step(fs) -> None:
    with _hold_lock:
        party = _party(fs)
        if party is None or len(party) < 2:
            return
        if not all(_waiting(p) and getattr(p, "_coop_self", None) for p in party):
            return
        states = [war.coop_state(p) for p in party]
        if any(st.get("built") for st in states):
            return
        for st in states:
            st["built"] = True
        for src in party:
            for dst in party:
                if dst is src:
                    continue
                me = src._coop_self
                pu = war.puppet(dst, src.account_id)
                pu["pos"] = me[:4]
                if ghosts.show_hero(src, dst, war.WARS[src.account_id], me[4], me[:4]):
                    pu["cmd"] = (me[0], me[2])
        for src in party:
            for u in list((getattr(src, "_coop_npcs", None) or {}).keys()):
                enemies.mirror_npc(src, u)
        for dst in party:
            expect = []
            for src in party:
                if src is dst:
                    continue
                ghost = war.puppet(dst, src.account_id).get("uuid")
                if ghost:
                    expect.append(ghost)
                for rec in (getattr(src, "_coop_npcs", None) or {}).values():
                    copy = (rec.get("mirrors") or {}).get(dst.account_id)
                    if copy:
                        expect.append(copy)
            war.coop_state(dst)["expect"] = len(expect)
            war.rpc(dst, "coop_expect", expect)
            dst.log(f"[coop] synced start: {dst.account_id} is sent {len(expect)} ghosts / enemy copies")

        # Lets the clients start that still wait, when not every ghost was confirmed in time.
        def expired() -> None:
            with _hold_lock:
                _go([p for p, st in zip(party, states) if getattr(p, "_coop", None) is st], "not every ghost was confirmed in time")
        _later(BUILD_TIMEOUT, expired)


# Notes that the client `fs` loaded all its ghosts; when every member has, all start together.
def relay_loaded(fs: "FightSession") -> None:
    with _hold_lock:
        war.coop_state(fs)["loaded"] = True
        party = _party(fs)
        if party and all(_waiting(p) and war.coop_state(p).get("built") and war.coop_state(p).get("loaded") for p in party):
            _go(party, "everyone has everyone's ghosts")


# Lets the enemies attack once every client has finished its intro; a client without partners is let go at once.
def _engage_step(fs: "FightSession") -> None:
    with _hold_lock:
        w = war.WARS.get(fs.account_id)
        if not w or not w.get("partners"):
            war.rpc(fs, "coop_engage")
            return
        party = _party(fs)
        if party is None:
            return
        states = [war.coop_state(p) for p in party]
        if all(st.get("ready") for st in states) and not any(st.get("engaged") for st in states):
            for p, st in zip(party, states):
                st["engaged"] = True
                war.rpc(p, "coop_engage")
            fs.log("[coop] every intro is over: the enemies may attack")


# Logs the enemy wave that a client reports, or the enemy of it that failed to be made.
def relay_wave(fs: "FightSession", args: tuple, failed: bool = False) -> None:
    a = list(args)
    if failed:
        fs.log(f"[coop] WAVE ENEMY FAILED: wave {a[0]} enemy {a[1]}: {a[2] if len(a) > 2 else ''}")
    else:
        fs.log(f"[coop] wave {a[0]} ({a[1]}, level {a[2]}): {a[3] if len(a) > 3 else ''}")


# Notes that the client `fs` finished its intro, and shows the ready partners to each other and their enemies on both.
def relay_ready(fs) -> None:
    st = war.coop_state(fs)
    st["ready"] = True
    _engage_step(fs)
    w = war.WARS.get(fs.account_id)
    if not w or not w["partners"]:
        return
    partners = war.partners(fs.account_id)
    for q in partners:
        qw = war.WARS.get(q.account_id)
        if not qw:
            continue
        qst = war.coop_state(q)
        if not qst.get("ready"):
            continue
        me = getattr(q, "_coop_self", None)
        if me:
            pu = war.puppet(fs, q.account_id)
            pu["pos"] = me[:4]
            if ghosts.show_hero(q, fs, qw, me[4], me[:4]):
                pu["cmd"] = (me[0], me[2])
        mine = getattr(fs, "_coop_self", None)
        if mine:
            qpu = war.puppet(q, fs.account_id)
            qpu["pos"] = mine[:4]
            if ghosts.show_hero(fs, q, w, mine[4], mine[:4]):
                qpu["cmd"] = (mine[0], mine[2])
    for u in list((getattr(fs, "_coop_npcs", None) or {}).keys()):
        enemies.mirror_npc(fs, u)
    for q in partners:
        for u in list((getattr(q, "_coop_npcs", None) or {}).keys()):
            enemies.mirror_npc(q, u)
