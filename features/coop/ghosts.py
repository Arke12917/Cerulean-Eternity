# Shows each player's hero to the partners as a ghost, and relays what the hero does.

from typing import TYPE_CHECKING
import math
import threading
import time

import state_store
from features.coop.data import CAMP_FRIEND, PUPPET_BASE, PUPPET_UUID, USE_GHOST
from features.coop import enemies, war

if TYPE_CHECKING:
    from fighted import Session as FightSession


# Shows the death of a hero of `fs` on every partner: its ghost plays the death and is removed 3 seconds later.
def relay_died(fs) -> None:
    for p in war.partners(fs.account_id):
        pu = war.puppet(p, fs.account_id)
        if not pu.get("uuid"):
            continue
        pu["dead_hero"] = pu.get("hero")
        pu["dying"] = pu["uuid"]
        war.rpc(p, "coop_died", pu["uuid"])
        fs.log(f"[coop] a hero of {fs.account_id} died: {p.account_id}'s ghost plays its death")
        dead_uuid = pu["uuid"]

        # Removes the ghost after its death, unless it was replaced by another one meanwhile.
        def gone(p=p, pu=pu, dead_uuid=dead_uuid) -> None:
            if pu.get("uuid") == dead_uuid:
                war.remove_puppet(p, fs.account_id)
        t = threading.Timer(3.0, gone)
        t.daemon = True
        t.start()


# The character id of the hero object `huuid` of `fs`, or None.
def hero_buddy(fs, huuid):
    return (getattr(fs, "_hero_uuid_to_buddy_id", None) or {}).get(huuid)


# The weapon id of the weapon that the account's character `buddy` holds, 0 for none.
def _weapon_of(account_id, buddy):
    s = war.gate_session(account_id)
    try:
        b = s.roster.card(buddy) if (s is not None and buddy) else None
        inst_id = int((b or {}).get("weapon") or 0)
        inst = state_store.get_instance(account_id, inst_id) if inst_id else None
        return int(inst["weapon_id"]) if inst else 0
    except Exception:
        return 0


# Shows the hero of `fs` on the client `p` at `pos`, as a ghost or else as a friendly NPC; gives whether anything was done.
# The hero that is already shown is left alone, another one is put on the bench, and one from the bench is brought back.
def show_hero(fs, p, w, hero, pos) -> bool:
    st = war.coop_state(p)
    pu = war.puppet(p, fs.account_id)
    if pu.get("dead_hero") is not None:
        if pu["dead_hero"] == hero:
            return False
        pu["dead_hero"] = None
    if pu["uuid"] is not None and pu["hero"] == hero:
        return False
    if pu["uuid"] is not None:
        war.bench_puppet(p, fs.account_id)
    back = (pu.get("bench") or {}).pop(hero, None)
    if back is not None:
        pu["uuid"], pu["hero"], pu["ghost"], pu["born"] = back, hero, True, 0.0
        x, y, z, d = pos
        war.rpc(p, "coop_unbench", back, x, y, z, d)
        p.log(f"[coop] ghost of {fs.account_id} back on the field for {p.account_id} (hero {hero}, uuid {back})")
        return True
    weapon = _weapon_of(fs.account_id, hero)
    st["seq"] += 1
    pu["uuid"] = PUPPET_UUID + st["seq"]
    pu["hero"] = hero
    pu["born"] = time.time()
    x, y, z, d = pos
    entry = None
    if USE_GHOST:
        try:
            from features.battle_team import heroes as squad
            body = squad.squad_body(fight_team={"main_pos": 1, "buddys": [{"buddy_id": hero, "pos": 1, "buddy_type": 1}]},
                                                  account_id=fs.account_id, hero_uuid=pu["uuid"])
            entry = body["hero_list"][0]
        except Exception as e:
            fs.log(f"[coop] ghost entry for hero {hero} failed ({e}): NPC puppet")
    pu["ghost"] = entry is not None
    if entry is not None:
        war.rpc(p, "coop_create_hero", pu["uuid"], x, y, z, d, entry, hero, weapon, w["level"], w["name"])
    else:
        war.rpc(p, "create_npc_new", pu["uuid"], PUPPET_BASE + hero, x, y, z, d, CAMP_FRIEND, w["level"], None, 0, w["name"], str(weapon))
    p.log(f"[coop] puppet of {fs.account_id} (hero {hero}, weapon {weapon}) created for {p.account_id} at ({x:.1f}, {z:.1f})")
    idx = (getattr(fs, "_coop_anim", None) or {}).get(hero)
    if idx:
        uuid = pu["uuid"]

        # Plays the stance on the new ghost, unless it was replaced meanwhile.
        def apply() -> None:
            if pu.get("uuid") == uuid:
                war.rpc(p, "coop_set_anim", uuid, idx)
        threading.Timer(1.0, apply).start()
    return True


# The character that `fs` currently fights with.
def active_buddy(fs):
    return hero_buddy(fs, getattr(fs, "_active_hero_uuid", None))


# Passes an abort of an action of a hero of `fs` on to its partners' ghosts.
def relay_stop(fs, body: dict) -> None:
    if not (body or {}).get("is_abort"):
        return
    if not war.has_partners(fs.account_id) or hero_buddy(fs, int((body or {}).get("uuid") or 0)) is None:
        return
    for p in war.partners(fs.account_id):
        pu = war.puppet(p, fs.account_id)
        if pu.get("uuid"):
            war.rpc(p, "coop_abort", pu["uuid"])


# Notes the stance of the hero of `fs` and plays it on the partners' ghosts of that hero.
def relay_anim(fs, args: tuple) -> None:
    a = list(args)
    hero, idx = int(a[0]), int(a[1] or 0)
    if not hasattr(fs, "_coop_anim"):
        fs._coop_anim = {}
    fs._coop_anim[hero] = idx
    for p in war.ready_partners(fs):
        pu = war.puppet(p, fs.account_id)
        if pu.get("uuid") and pu.get("hero") == hero:
            war.rpc(p, "coop_set_anim", pu["uuid"], idx)


# Shows the cut-in of the ultimate of a hero of `fs` on the partners' ghosts of it.
def relay_cutin(fs: "FightSession", args: tuple) -> None:
    a = list(args)
    flag, hero = int(a[0]), int(a[1])
    scale = float(a[2]) if len(a) > 2 and a[2] is not None else 1.0
    for p in war.ready_partners(fs):
        pu = war.puppet(p, fs.account_id)
        if pu.get("uuid") and pu.get("hero") == hero:
            war.rpc(p, "coop_cutin", pu["uuid"], flag, scale)


# Shows the new active hero of `fs` on its partners, at the place of the old one.
def relay_switch(fs) -> None:
    w = war.WARS.get(fs.account_id)
    if not w or not w["partners"]:
        return
    if not war.is_up(fs):
        return
    hero = active_buddy(fs)
    if not hero:
        return
    for p in war.partners(fs.account_id):
        pu = war.puppet(p, fs.account_id)
        if not pu.get("pos") or not war.is_up(p):
            continue
        show_hero(fs, p, w, hero, pu["pos"])


# Plays a skill that `fs` cast on its partners: an NPC's skill on its copies, or a hero's on its ghosts.
# The skill aims 4 units ahead, and a ghost that was just made waits until it is 0.6 seconds old.
# A hero that is on the bench does not cast.
def relay_cast(fs, body: dict) -> None:
    w = war.WARS.get(fs.account_id)
    if not w or not w["partners"]:
        return
    rec = (getattr(fs, "_coop_npcs", None) or {}).get(int((body or {}).get("uuid") or 0))
    if rec is not None:
        x, y, z, d = rec["pos"]
        rad = math.radians(d)
        for p, m in enemies.each_mirror(fs, rec):
            war.rpc(p, "cast_skill", m, 0, int((body or {}).get("skill_id") or 0), x + 4.0 * math.sin(rad), z + 4.0 * math.cos(rad))
        return
    hero = hero_buddy(fs, int((body or {}).get("uuid") or 0))
    if hero is None or not war.is_up(fs):
        return
    skill_id = int((body or {}).get("skill_id") or 0)
    for p in war.partners(fs.account_id):
        pu = war.puppet(p, fs.account_id)
        if not pu.get("pos") or not war.is_up(p):
            continue
        if hero != active_buddy(fs) and hero in (pu.get("bench") or {}):
            fs.log(f"[coop] off-field cast of hero {hero} (skill {skill_id}) of {fs.account_id} not replayed")
            continue
        show_hero(fs, p, w, hero, pu["pos"])
        if pu.get("uuid") is None:
            continue
        x, y, z, d = pu["pos"]
        rad = math.radians(d)
        tx, tz = x + 4.0 * math.sin(rad), z + 4.0 * math.cos(rad)

        # Casts the skill with the ghost, unless it was replaced meanwhile.
        def go(p=p, pu=pu, uuid=pu["uuid"], tx=tx, tz=tz) -> None:
            if pu.get("uuid") == uuid:
                war.rpc(p, "cast_skill", uuid, 0, skill_id, tx, tz)
        wait = 0.6 - (time.time() - pu["born"])
        if wait > 0:
            threading.Timer(wait, go).start()
        else:
            go()
