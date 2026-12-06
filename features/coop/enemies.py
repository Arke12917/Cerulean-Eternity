# Copies the host's enemies to the guests and relays what happens to them.

from typing import TYPE_CHECKING
from features.coop.data import CAMP_FRIEND, COOP_FOE_PHASE_OPS, MIRROR_FRIENDLY_NPCS, NPC_MIRROR_BASE
from features.coop import war

if TYPE_CHECKING:
    from fighted import Session as FightSession


# Makes the copy of the NPC `uuid` of `fs` on each ready partner that has none; friendly ones only when mirroring is on.
def mirror_npc(fs, uuid: int) -> None:
    rec = (getattr(fs, "_coop_npcs", None) or {}).get(uuid)
    if rec is None:
        return
    if not MIRROR_FRIENDLY_NPCS and rec.get("camp", CAMP_FRIEND) == CAMP_FRIEND:
        return
    mirrors = rec.setdefault("mirrors", {})
    for p in war.ready_partners(fs):
        if p.account_id in mirrors:
            continue
        pst = war.coop_state(p)
        pst["mseq"] += 1
        mirrors[p.account_id] = NPC_MIRROR_BASE + pst["mseq"]
        x, y, z, d = rec["pos"]
        enemy = rec.get("camp", CAMP_FRIEND) != CAMP_FRIEND
        war.rpc(p, "create_npc_new", mirrors[p.account_id], rec["res"], x, y, z, d, rec.get("camp", CAMP_FRIEND), rec["lvl"], None if enemy else rec.get("hp"), 0, "")
        if enemy and rec.get("hp"):
            war.rpc(p, "coop_set_hp", mirrors[p.account_id], rec["hp"])
        for op, v1, v2 in rec.get("phase_ops", ()):
            war.rpc(p, "coop_foe", mirrors[p.account_id], op, v1, v2)
        p.log(f"[coop] NPC {rec['res']} (camp {rec.get('camp', CAMP_FRIEND)}) of {fs.account_id} mirrored for {p.account_id} (uuid {uuid} -> {mirrors[p.account_id]})")


# Notes an NPC that the client `fs` created, with its position, camp and health, and copies it to the partners.
def relay_npc_new(fs, args: tuple) -> None:
    a = list(args)
    uuid, res = int(a[0]), int(a[1])
    x, y, z, d = [float(v or 0.0) for v in a[2:6]]
    if not hasattr(fs, "_coop_npcs"):
        fs._coop_npcs = {}
    camp = int(a[7]) if len(a) > 7 and a[7] else CAMP_FRIEND
    hp = float(a[8]) if len(a) > 8 and a[8] else None
    fs._coop_npcs[uuid] = {"res": res, "pos": (x, y, z, d), "lvl": int(a[6]) if len(a) > 6 else 1, "mirrors": {}, "camp": camp, "hp": hp}
    mirror_npc(fs, uuid)


# Each ready partner of `fs` with its copy of the NPC `rec`.
def each_mirror(fs, rec):
    for p in war.ready_partners(fs):
        m = (rec.get("mirrors") or {}).get(p.account_id)
        if m:
            yield p, m


# Moves the copies of an NPC of `fs` to the position it reports.
def relay_npc_pos(fs: "FightSession", args: tuple) -> None:
    a = list(args)
    rec = (getattr(fs, "_coop_npcs", None) or {}).get(int(a[0]))
    if rec is None:
        return
    x, y, z, d = [float(v or 0.0) for v in a[1:5]]
    rec["pos"] = (x, y, z, d)
    for p, m in each_mirror(fs, rec):
        war.rpc(p, "coop_set_pos", m, x, y, z, d)


# Sets the copies of an NPC of `fs` to the health it reports.
def relay_npc_hp(fs: "FightSession", args: tuple) -> None:
    a = list(args)
    rec = (getattr(fs, "_coop_npcs", None) or {}).get(int(a[0]))
    if rec is None:
        return
    rec["hp"] = float(a[1] or 0.0)
    for p, m in each_mirror(fs, rec):
        war.rpc(p, "coop_set_hp", m, rec["hp"])


# Passes an action of an enemy's script on to the copies of the host's enemy, or to all partners when it names no enemy.
def relay_foe(fs, args: tuple) -> None:
    w = war.WARS.get(fs.account_id)
    if not w or not w.get("host"):
        return
    a = list(args)
    uuid, op, v1, v2 = int(a[0] or 0), str(a[1]), int(a[2] or 0), int(a[3] or 0)
    extra = ()
    if len(a) > 4 and a[4] is not None:
        raw = a[4]
        extra = ([float(raw[k]) for k in sorted(raw)] if isinstance(raw, dict) else [float(x) for x in raw],)
    seen = getattr(fs, "_coop_foe_logged", None)
    if seen is None:
        seen = fs._coop_foe_logged = set()
    if (uuid, op, v1) not in seen:
        seen.add((uuid, op, v1))
        fs.log(f"[coop] enemy script action: {op} unit-uuid {uuid} value {v1} {v2}")
    if not uuid:
        for p in war.ready_partners(fs):
            war.rpc(p, "coop_foe", 0, op, v1, v2, *extra)
        return
    rec = (getattr(fs, "_coop_npcs", None) or {}).get(uuid)
    if rec is None:
        return
    if op in COOP_FOE_PHASE_OPS:
        rec.setdefault("phase_ops", []).append((op, v1, v2))
    for p, m in each_mirror(fs, rec):
        war.rpc(p, "coop_foe", m, op, v1, v2, *extra)


# Logs the missiles of enemies and their copies, up to 1500 lines, to see how they behave.
def trace_missile(fs, proto_name: str, body: dict) -> None:
    w = war.WARS.get(fs.account_id)
    if not w or not w.get("partners") or not body:
        return
    if getattr(fs, "_coop_missile_lines", 0) >= 1500:
        return
    uuid = int(body.get("uuid") or 0)
    mine = getattr(fs, "_coop_npcs", None) or {}
    copy = any((rec.get("mirrors") or {}).get(fs.account_id) == uuid and rec.get("camp") != CAMP_FRIEND
               for p in war.partners(fs.account_id) for rec in list((getattr(p, "_coop_npcs", None) or {}).values()))
    if not copy and (mine.get(uuid) or {}).get("camp") in (None, CAMP_FRIEND):
        return
    live = getattr(fs, "_coop_missile_ids", None)
    if live is None:
        live = fs._coop_missile_ids = {}
    rtid = body.get("missile_rtid")
    if proto_name == "c2gs_cast_missile":
        live[rtid] = body.get("missile_id")
        text = f"created {body.get('missile_id')} rtid {rtid}"
    else:
        text = f"removed {live.pop(rtid, '?')} rtid {rtid}"
    fs._coop_missile_lines = getattr(fs, "_coop_missile_lines", 0) + 1
    fs.log(f"[coop-missile] {fs.account_id} {'copy' if copy else 'enemy'} {uuid}: {text}")


# Plays the action of an NPC of `fs` on its copies.
def relay_act(fs: "FightSession", args: tuple) -> None:
    a = list(args)
    rec = (getattr(fs, "_coop_npcs", None) or {}).get(int(a[0]))
    if rec is None:
        return
    for p, m in each_mirror(fs, rec):
        war.rpc(p, "coop_act", m, str(a[1]), int(a[2] or 0), int(a[3] or 0))


# Passes a hit on a copy of the host's enemy to the host, who owns the real enemy.
def relay_hit(fs: "FightSession", args: tuple) -> None:
    a = list(args)
    mirror = int(a[0])
    w = war.WARS.get(fs.account_id)
    host = war.fight_of(w["host_acct"]) if w and w.get("host_acct") and w["host_acct"] != fs.account_id else None
    if host is None or host not in war.ready_partners(fs):
        return
    for uuid, rec in (getattr(host, "_coop_npcs", None) or {}).items():
        if (rec.get("mirrors") or {}).get(fs.account_id) == mirror:
            war.rpc(host, "coop_hit", uuid, float(a[1] or 0.0))
            return


# Passes the host's result to its partners, with the clear time for the result screen when the host won.
# Only the host's result counts.
def relay_fight_end(fs, body: dict) -> None:
    w = war.WARS.get(fs.account_id)
    if not w or not w.get("host") or not w["partners"]:
        return
    is_win = war.fight_end_won(body)
    seconds = None
    if is_win and getattr(fs, "_boss_fight_start_time", None) is not None:
        try:
            seconds = fs.scene_state._hud_clear_time(body or {}, fs._boss_fight_start_time)[0]
        except Exception as e:
            fs.log(f"[coop] clear time unavailable: {e}")
    for g in war.partners(fs.account_id):
        if seconds is not None:
            try:
                g.gate_calls.coop_push_result(seconds)
            except Exception as e:
                g.log(f"[coop] result screen data failed: {e}")
        g.push("gs2c_fight_end", {"is_win": is_win})
        g.log(f"[coop] the host's fight_end ({is_win}) relayed to {g.account_id}")


# Removes the copies of the NPC `uuid` that `fs` removed from the partners' scenes.
def relay_npc_removed(fs: "FightSession", uuid: int) -> None:
    rec = (getattr(fs, "_coop_npcs", None) or {}).pop(uuid, None)
    war_id = (war.WARS.get(fs.account_id) or {}).get("war")
    for acct, m in ((rec or {}).get("mirrors") or {}).items():
        p = war.stage_session(acct, war_id)
        if p is not None:
            war.rpc(p, "remove_npc", m)
