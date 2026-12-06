# The state of a co-op war: who fights with whom, the ghosts of the partners, and retrying or leaving the stage.

import json
import threading

import account_registry
from features.coop.data import ERR_NOT_CAPTAIN


# The live gate session of the account, or None.
def gate_session(account_id: str):
    st = account_registry.REGISTRY.get(account_id)
    return st.gate_session if st is not None else None


# Account -> that account's part in its war.
# It holds whether the account is the host, the host's account and the partners (every other member).
# It also holds the account's character, weapon, level and name, the difficulty and the war number.
# The record outlives the stage, since a retry leaves the scene first.
WARS: dict = {}


# The difficulty of the account's co-op stage, None without one.
def war_difficulty(account_id: str):
    return (WARS.get(account_id) or {}).get("difficulty")


# Whether the result a client reported is a win; no result at all counts as a win, the game's own default.
def fight_end_won(body: dict) -> bool:
    from core import seri
    try:
        args = seri.unpack((body or {}).get("pack_args", "")) or []
    except Exception:
        args = []
    return bool(args[0]) if args else True


# The fight session of the account while it is in this war's stage, or None.
# It is in the stage when the war is the same and its fight is on the point it entered the war with.
def stage_session(account_id, war_id):
    w = WARS.get(account_id)
    f = fight_of(account_id)
    if f is None or w is None or w.get("war") != war_id or w.get("point") is None or getattr(f, "current_point_id", None) != w["point"]:
        return None
    return f


# The fight sessions of the other members of the account's war that are in its stage, none while the account is in another stage.
def partners(account_id: str) -> list:
    w = WARS.get(account_id)
    if w is None or (fight_of(account_id) is not None and stage_session(account_id, w.get("war")) is None):
        return []
    return [f for f in (stage_session(a, w.get("war")) for a in w.get("partners") or ()) if f is not None]


# Whether the account is in a war that has other members.
def has_partners(account_id: str) -> bool:
    w = WARS.get(account_id)
    return bool(w and w.get("partners"))


# Decides whether the account may start or retry the stage: gives an error code, 0 for allowed.
# The host's retry makes every partner retry too, so that all start together, and a guest's own retry is refused.
def on_challenge(sess) -> int:
    w = WARS.get(sess.account_id)
    if w is None:
        return 0
    if w.get("go"):
        w["go"] = False
        w["point"] = sess.run_state.point_id
        return 0
    if w.get("host"):
        w["point"] = sess.run_state.point_id
        w["gen"] = w.get("gen", 0) + 1
        for p in w.get("partners") or ():
            pw = WARS.get(p)
            pf = stage_session(p, w.get("war"))
            if pw is not None and pf is not None:
                pw["go"] = True
                rpc(pf, "coop_retry")
                sess.log(f"[coop] the host's retry: {p} is told to retry too")
        return 0
    sess.log(f"[coop] {sess.account_id} (guest) tried to retry: refused, only the host retries")
    return ERR_NOT_CAPTAIN


# The live fight session of the account, or None.
def fight_of(account_id):
    st = account_registry.REGISTRY.get(account_id)
    return st.fight_session if st is not None else None


# Calls the scene function `method` with `args` in the stage of the fight session `fs`.
def rpc(fs, method: str, *args) -> None:
    from core import seri
    try:
        fs.push("gs2c_call_scene", {"method": method, "pack_args": seri.pack(*args)})
    except Exception as e:
        fs.log(f"[coop] scene rpc {method} -> {fs.account_id} failed: {e}")


# The co-op state of a client: not ready, the counters for ghost and enemy copy ids, and no ghosts.
def _new_state() -> dict:
    return {"ready": False, "seq": 0, "mseq": 0, "pups": {}}


# Starts the co-op state of a client whose stage scene is up; the ghosts follow with the partners' first positions.
def on_scene_ready(fs) -> None:
    fs._coop = _new_state()
    fs._coop_self = None
    fs._coop_hero_uuid = None
    fs._coop_npcs = {}
    fs._coop_anim = {}


# The co-op state of the fight session `p`, made on first use.
def coop_state(p) -> dict:
    st = getattr(p, "_coop", None)
    if st is None:
        st = p._coop = _new_state()
    return st


# The ghost of the player `src` on the client `p`: its id, hero, last position, spawn time, last move and the hero that died.
def puppet(p, src):
    pups = coop_state(p).setdefault("pups", {})
    pu = pups.get(src)
    if pu is None:
        pu = pups[src] = {"uuid": None, "hero": None, "pos": None, "born": 0.0, "cmd": None, "dead_hero": None}
    return pu


# Removes the ghost of `src` from the client `p`.
def remove_puppet(p, src) -> None:
    pu = puppet(p, src)
    if pu.get("uuid"):
        rpc(p, "remove_npc", pu["uuid"])
        pu["uuid"] = None
        pu["hero"] = None


# Takes the ghost of `src` off the field of `p`, keeping it to bring back when its hero returns; others are removed.
def bench_puppet(p, src) -> None:
    pu = puppet(p, src)
    if not pu.get("uuid"):
        return
    if not pu.get("ghost") or pu.get("dying") == pu["uuid"]:
        remove_puppet(p, src)
        return
    pu.setdefault("bench", {})[pu["hero"]] = pu["uuid"]
    rpc(p, "coop_bench", pu["uuid"])
    pu["uuid"] = None
    pu["hero"] = None


# Removes the ghost of `src` and the ones that were kept, from the client `p`.
def remove_all_puppets(p, src) -> None:
    remove_puppet(p, src)
    pu = puppet(p, src)
    for uuid in (pu.pop("bench", None) or {}).values():
        rpc(p, "remove_npc", uuid)


# Logs a message that a client in a war sent, to see what the clients really send.
def trace(fs, proto_name: str, body: dict) -> None:
    if has_partners(fs.account_id):
        fs.log(f"[coop-trace] {fs.account_id} {proto_name} {json.dumps(body, default=str)[:160]}")


# Whether the client `p` has its scene built or ready.
def is_up(p) -> bool:
    st = coop_state(p)
    return bool(st.get("ready") or st.get("built"))


# The partners of `fs` whose scenes are up, none while its own is not.
def ready_partners(fs) -> list:
    if not is_up(fs):
        return []
    return [p for p in partners(fs.account_id) if is_up(p)]


# Clears the co-op state of the client `fs` that left its stage: its ghosts and the copies of its enemies go from the partners.
# When the host left, the partners are told to leave too, 5 seconds later unless the host retried.
def on_fight_closed(fs) -> None:
    w = WARS.get(fs.account_id)
    if w is None or w.get("point") is None or getattr(fs, "current_point_id", None) != w["point"]:
        return
    if w.get("host") and w.get("partners"):
        gen = w.get("gen", 0)
        acct = fs.account_id

        # Tells the partners to leave the stage, unless the host retried and so started a new round.
        def kick() -> None:
            w2 = WARS.get(acct)
            if w2 is None or w2.get("gen", 0) != gen:
                return
            for a in w2.get("partners") or ():
                pf = stage_session(a, w2.get("war"))
                if pf is not None:
                    rpc(pf, "coop_exit")
                    pf.log(f"[coop] the host ({acct}) left the stage: {a} is told to leave too")
        t = threading.Timer(5.0, kick)
        t.daemon = True
        t.start()
    w = WARS.get(fs.account_id)
    if not w or not w["partners"]:
        return
    for p in partners(fs.account_id):
        remove_all_puppets(p, fs.account_id)
        for rec in (getattr(fs, "_coop_npcs", None) or {}).values():
            m = (rec.get("mirrors") or {}).get(p.account_id)
            if m:
                rpc(p, "remove_npc", m)
        p.log(f"[coop] puppet of {fs.account_id} removed for {p.account_id}")
    fs._coop_npcs = {}
