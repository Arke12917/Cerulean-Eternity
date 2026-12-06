# What a fight keeps of its heroes' energy, damage and deaths, and the buffs a game mode puts on them.

from typing import Optional
import math

from features.combat_energy import data as energy, link as combo_link
from features.fight_connection import data as fight_connection
from core import seri
from features.achievements import rules as achievement_rules
from features.material_stages import data as material_data
from features.head_librarian import data as librarian_data

from features.battle_team.fight_buffs import ModeBuffs
from core.router import Request
from core.router import Router


# The hero combat state of one fight connection.
class HeroCombat(ModeBuffs):
    # `fight` is the fight session whose hero combat this is.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to
        self._energy_combo = None    # the combo meter of the God NPC, None until the game reports it
        self._energy_combo_max = 1000.0    # the most the combo meter holds, 1000 as in the game's own data
        self._energy_unhandled: set = set()    # the energy magics already logged as not modelled, so each is logged once
        self._energy_log_n = 0    # how many energy changes were logged; the log stops at 600 so a long fight does not fill it
        self._link = combo_link.ComboLink()    # the model of the combo link, which follows the combo meter
        self._unknown_killers_logged: set = set()    # the unknown killers already logged, so each is logged once

    # Tells `router` which messages this feature answers.
    def register(self, router: Router) -> None:
        router.add("c2gs_magic_damage", self._on_magic_damage)
        router.add("c2gs_report_magic_action", self._on_report_magic_action)

    # Applies the energy change of the magic `m` to the meters the server models: a hero's ultimate or the combo meter.
    # Magics that are not modelled (ratio values, unknown attacker attributes) are logged once and ignored.
    def _energy_apply(self, m) -> None:
        row = energy.MAGICS.get(m.get("magic_id"))
        if row is None:
            return
        tgt = m.get("target_uuid")
        attr = row["attr"]
        meter = self._energy_meter(attr, tgt)
        if meter is None:
            return
        cur, vmax = meter
        level = int(m.get("magic_level") or 1)
        value = self._energy_change(row, m, level)
        if value is None:
            return
        new, value = self._energy_new_level(row, attr, tgt, cur, vmax, value)
        if round(new, 2) != round(cur, 2) and self._energy_log_n < 600:
            self._energy_log_n += 1
            self._fight.log(f"[fs] ENERGY uuid={tgt} attr={attr} {cur:.2f}->{new:.2f} magic={m.get('magic_id')} "
                     f"lvl={level} st={row['set_type']} val={value}")
        self._energy_store(attr, tgt, cur, new, vmax)

    # The current level and the most of the meter that `attr` names for the unit `tgt`, or None when the server does not model it.
    # A hero's ultimate is modelled for a living hero, and the combo meter for the God NPC.
    def _energy_meter(self, attr, tgt) -> Optional[tuple]:
        if attr == energy.ULT:
            if tgt not in self._fight._energy_ult or (tgt in self._fight._died_hero_uuids and tgt not in self._fight._revived_hero_uuids):
                return None
            return self._fight._energy_ult[tgt], self._fight._energy_ult_max.get(tgt, 100.0)
        if attr == energy.COMBO:
            if tgt != energy.GOD_UUID:
                return None
            return (self._energy_combo or 0.0), self._energy_combo_max
        return None

    # The change in the meter that the magic `m` of table row `row` makes at magic level `level`.
    # It is None, and logged once, for a ratio value type or an attacker attribute the server does not know.
    def _energy_change(self, row: dict, m: dict, level: int):
        vals = row["vals"]
        value = vals[level - 1] if 1 <= level <= len(vals) else vals[-1]
        if row["value_type"] != 1:
            self._energy_note_unhandled((m.get("magic_id"), "ratio"),
                                        f"[fs] energy tracker: magic {m.get('magic_id')} has a ratio value type, not modelled")
            return None
        if row["ratio_attr"]:
            att = m.get("uuid")
            if row["ratio_attr"] == energy.ULT_MAX and att in self._fight._energy_ult_max:
                att_val = self._fight._energy_ult_max[att]
            elif row["ratio_attr"] == energy.COMBO_MAX and att == energy.GOD_UUID:
                att_val = self._energy_combo_max
            else:
                self._energy_note_unhandled((m.get("magic_id"), "ratio_attr"),
                                            f"[fs] energy tracker: magic {m.get('magic_id')} scales by attacker attr "
                                            f"{row['ratio_attr']} of {att}, not known")
                return None
            offset = max(att_val - row["limit_value"], 0)
            if row["limit_divide"] > 0:
                offset = math.floor(offset / row["limit_divide"])
            value = round(offset * value / 10000, 2) if offset > 0 else 0
        if row.get("kind") == "recovery":
            value = -abs(value) if row["set_type"] == 1 else abs(value)
        return value

    # Logs `text` the first time a magic is found not modelled for the reason `key`, so each is logged once.
    def _energy_note_unhandled(self, key, text) -> None:
        if key not in self._energy_unhandled:
            self._energy_unhandled.add(key)
            self._fight.log(text)

    # The new level of the meter after the change `value` from the level `cur`, kept between 0 and `vmax`.
    # The change as applied comes with it.
    # A set type 2 magic sets the meter, and a hero's ultimate gain or spend bonus scales a change.
    def _energy_new_level(self, row: dict, attr, tgt, cur, vmax, value) -> tuple:
        if row["set_type"] == 2 and row.get("kind") != "recovery":
            new = float(value)
        else:
            if attr == energy.ULT:
                gain, spend = self._fight._energy_extra.get(tgt, (0.0, 0.0))
                value = value * (1 + (gain if value > 0 else spend) / 10000)
            new = cur + value
        return min(max(new, 0.0), vmax), value

    # Stores the new level of the meter: a hero's ultimate, or the combo meter, which the combo link model follows.
    def _energy_store(self, attr, tgt, cur, new, vmax) -> None:
        if attr == energy.ULT:
            self._fight._energy_ult[tgt] = new
        else:
            if self._link.energy_stage == -1:
                self._link.on_meter(cur / vmax)
            self._energy_combo = new
            if self._link.on_meter(new / vmax):
                self._fight.log(f"[fs] LINK model: meter {new:.1f} -> stage {self._link.stage}, child {self._link.child}, "
                         f"energy stage {self._link.energy_stage}, hold {self._link.hold}")

    # Test rig: fills the combo meter of the God NPC at once, by aborting its drain and casting the full-energy magic.
    def _rig_push_combo_energy(self) -> None:
        GOD = 9999
        self._fight.push("gs2c_call_scene", {
            "method": "abort_magic_by_id", "pack_args": seri.pack(GOD, 403210036)})
        self._fight.push("gs2c_call_scene", {
            "method": "cast_magic", "pack_args": seri.pack(GOD, GOD, 403210032, 1)})
        self._fight.log("[fs] TEST RIG pushed full Combo energy on the God npc (abort 403210036, cast 403210032)")

    # Test rig: sets the combo meter of the God NPC to `amount`, by casting the biggest base magic and then the step magics.
    def _rig_push_combo_amount(self, amount: int) -> None:
        GOD = energy.GOD_UUID
        self._fight.push("gs2c_call_scene", {
            "method": "abort_magic_by_id", "pack_args": seri.pack(GOD, 403210036)})
        base, base_magic, base_level = next((b for b in self._fight._COMBO_BASES if b[0] <= amount), self._fight._COMBO_BASES[-1])
        casts = [(base_magic, base_level)]
        rest = amount - base
        for step, magic in self._fight._COMBO_STEPS:
            n, rest = divmod(rest, step)
            casts += [(magic, 1)] * n
        for magic_id, level in casts:
            self._fight.push("gs2c_call_scene", {
                "method": "cast_magic", "pack_args": seri.pack(GOD, GOD, int(magic_id), int(level))})
        self._fight.log(f"[fs] TEST RIG combo meter set to {amount} (base {base}, {len(casts)} cast(s))")

    # Reads the reported magic actions: counts the damage dealt and taken per hero, the deaths and the energy changes.
    # A hit is the pair of a start action and its end action, and the hit points it took are the difference.
    # `actions` are the reported magic actions in the order the game sent them, so a start comes before its end.
    def _tally_magic_action_damage(self, actions) -> None:
        if not actions:
            return
        stack = []
        for a in actions:
            t = a.get("type")
            m = a.get("magic") or {}
            if t == self._fight._MAGIC_ACTION_SET_NPC_STATUS:
                if m.get("npc_status") == self._fight._CHAR_STATE_DIE:
                    self._note_enemy_killed(m.get("uuid"))
                    self._record_hero_death(m.get("uuid"), "magic_action")
                continue
            if t == self._fight._MAGIC_ACTION_START:
                if m.get("hp") is not None and m.get("target_uuid") is not None:
                    self._fight._last_damager[m.get("target_uuid")] = m.get("uuid")
                stack.append((m.get("uuid"), m.get("target_uuid"), m.get("hp"), m.get("magic_id")))
                self._energy_apply(m)
                if m.get("magic_id") == energy.BURST_MAGIC:
                    self._link.burst_start()
                    self._fight.log(f"[fs] LINK model: combo burst started (stage {self._link.stage})")
            elif t == energy.REMOVE_ACTION and m.get("magic_id") == energy.BURST_MAGIC:
                self._link.burst_end()
                self._fight.log(f"[fs] LINK model: combo burst ended -> stage {self._link.stage}, child {self._link.child}")
                continue
            elif t == self._fight._MAGIC_ACTION_START_END:
                if not stack:
                    continue
                atk, tgt, hp_before, hit_magic = stack.pop()
                hp_after = m.get("hp")
                if hp_before is None or hp_after is None:
                    continue
                if tgt in self._fight._hero_uuid_to_buddy_id:
                    self._fight._hero_hp[tgt] = hp_after
                delta = hp_before - hp_after
                if delta == 0:
                    continue
                self._fight._magic_damage_count += 1
                if delta > 0:
                    if tgt not in self._fight._hero_uuid_to_buddy_id:
                        self._fight.training._train_add(atk, delta)
                    if tgt in self._fight._hero_uuid_to_buddy_id:
                        self._fight.tome._curse_ring_fight_damaged = True
                        self._fight._hero_hit_magics[hit_magic] = self._fight._hero_hit_magics.get(hit_magic, 0) + 1
                    if atk in self._fight._hero_uuid_to_buddy_id:
                        d = self._fight._damage_tally.setdefault(atk, {})
                        d[3] = d.get(3, 0.0) + delta
                    if tgt in self._fight._hero_uuid_to_buddy_id:
                        d = self._fight._damage_tally.setdefault(tgt, {})
                        d[1] = d.get(1, 0.0) + delta
                elif tgt in self._fight._hero_uuid_to_buddy_id:
                    d = self._fight._damage_tally.setdefault(tgt, {})
                    d[2] = d.get(2, 0.0) + (-delta)
        self._fight.training._train_flush()

    # The damage record of the fight for the result screen: per hero the damage dealt, taken and healed, as wire entries.
    def _build_damage_record(self) -> list:
        out = []
        for uuid, by_type in self._fight._damage_tally.items():
            buddy_id = self._fight._hero_uuid_to_buddy_id.get(uuid)
            if buddy_id is None:
                continue
            for rec_type, value in by_type.items():
                if value:
                    out.append({"type": rec_type, "character_id": buddy_id,
                                "value": float(value)})
        self._fight.log(f"[fs] damage_record: {len(out)} entries from "
                 f"{self._fight._magic_damage_count} damage pairs; dealt per character "
                 f"{ {e['character_id']: int(e['value']) for e in out if e['type'] == 3} }")
        return out

    # Answers a reported magic damage and counts it in the damage tally, dealt by and taken by the heroes.
    def _on_magic_damage(self, request: Request) -> None:
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        if session_id is not None:
            self._fight.send_reply(proto_name, session_id, {"errcode": 0}, proto_id)
        try:
            atk = body.get("uuid")
            vic = body.get("target_uuid")
            delta = float(body.get("orig_hp", 0.0)) - float(body.get("cur_hp", 0.0))
            self._fight._magic_damage_count += 1
            if delta > 0:
                if atk in self._fight._hero_uuid_to_buddy_id:
                    t = self._fight._damage_tally.setdefault(atk, {})
                    t[3] = t.get(3, 0.0) + delta
                if vic in self._fight._hero_uuid_to_buddy_id:
                    t = self._fight._damage_tally.setdefault(vic, {})
                    t[1] = t.get(1, 0.0) + delta
                    _mid = body.get("magic_id")
                    self._fight._hero_hit_magics[_mid] = self._fight._hero_hit_magics.get(_mid, 0) + 1
            elif delta < 0 and vic in self._fight._hero_uuid_to_buddy_id:
                t = self._fight._damage_tally.setdefault(vic, {})
                t[2] = t.get(2, 0.0) + (-delta)
            if self._fight._magic_damage_count <= 8:
                self._fight.log(f"[fs] c2gs_magic_damage #{self._fight._magic_damage_count}: "
                         f"atk={atk} vic={vic} magic_id={body.get('magic_id')} "
                         f"orig_hp={body.get('orig_hp')} cur_hp={body.get('cur_hp')} "
                         f"delta={delta:.1f}")
        except Exception as e:
            self._fight.log(f"[fs] c2gs_magic_damage tally failed: {e}")
        return

    # Answers reported magic actions, then credits their markers, tallies their damage and counts the magics of a linear stage.
    # Actions that are only dodge noise are not logged.
    def _on_report_magic_action(self, request: Request) -> None:
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        if session_id is not None:
            self._fight.send_reply(proto_name, session_id, {"errcode": 0}, proto_id)
        actions = body.get("magic_action_list") or []
        try:
            self._fight.tome._credit_light_dust_markers(actions)
        except Exception as e:
            self._fight.log(f"[fs] Light Dust marker credit failed: {e}")
        try:
            self._tally_magic_action_damage(actions)
        except Exception as e:
            self._fight.log(f"[fs] magic-action damage tally failed: {e}")
        if self._fight.current_point_id in librarian_data.STAGES:
            for a in actions:
                if a.get("type") == 1:
                    mid = (a.get("magic") or {}).get("magic_id")
                    if mid is not None:
                        self._fight._linear_magic_hist[mid] = self._fight._linear_magic_hist.get(mid, 0) + 1
        if actions:
            real_magic_ids = {a.get("magic", {}).get("magic_id")
                               for a in actions if a.get("magic", {}).get("magic_id") is not None}
            if real_magic_ids and real_magic_ids <= fight_connection.DODGE_NOISE_MAGICS:
                return
            for a in actions:
                magic = a.get("magic") or {}
                self._fight.log(f"[fs] c2gs_report_magic_action: type={a.get('type')} "
                         f"uuid={magic.get('uuid')} target_uuid={magic.get('target_uuid')} "
                         f"magic_id={magic.get('magic_id')} magic_level={magic.get('magic_level')} "
                         f"hp={magic.get('hp')} energy={magic.get('energy')} "
                         f"skill_major_id={magic.get('skill_major_id')} "
                         f"talent_id={magic.get('talent_id')}")
        else:
            self._fight.log("[fs] c2gs_report_magic_action: empty/undecoded magic_action_list")
        return

    # Records that `uuid` died from `source`: a hero is counted once, anything else is handled as a defeated enemy.
    # The first hero death of a material stage also tells the gate, which fails the stage's objective.
    def _record_hero_death(self, uuid, source: str, attacker=None) -> None:
        if uuid not in self._fight._hero_uuid_to_buddy_id:
            self._fight.curse_events._on_enemy_defeated(uuid, source)
            return
        self._fight.tome._curse_ring_dead_heroes.add(uuid)
        self._fight._revived_hero_uuids.discard(uuid)
        if uuid in self._fight._died_hero_uuids:
            return
        self._fight._died_hero_uuids.add(uuid)
        self._fight.log(f"[fs] hero death: uuid={uuid} "
                 f"buddy_id={self._fight._hero_uuid_to_buddy_id.get(uuid)} via {source} "
                 f"(died_count={len(self._fight._died_hero_uuids)})")
        if (len(self._fight._died_hero_uuids) == 1
                and self._fight.current_point_id in material_data.STAGES):
            try:
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    gate_session.materials.hero_died(self._fight.current_point_id)
                else:
                    self._fight.log("[fs] first hero death -- no live gate session to push "
                             "the live objective-fail re-push")
            except Exception as e:
                self._fight.log(f"[fs] material death-fail re-push failed: {e}")

    # Records that the heroes `uuids` were revived: they leave the Tome's dead list and count as revived.
    def note_heroes_revived(self, uuids: list) -> None:
        for u in uuids:
            self._fight.tome._curse_ring_dead_heroes.discard(u)
            if u in self._fight._died_hero_uuids:
                self._fight._revived_hero_uuids.add(u)
        self._fight._revive_cnt += max(1, len(uuids))

    # Counts an enemy kill for the achievements that depend on what killed it, when its killer is an NPC of a known kind.
    def _note_enemy_killed(self, victim) -> None:
        try:
            info = self._fight._npc_info.get(victim)
            if not info or info[2] != 2 or victim in self._fight._hero_uuid_to_buddy_id:
                return
            killer = self._fight._last_damager.get(victim)
            if killer is None or killer in self._fight._hero_uuid_to_buddy_id:
                return
            kinfo = self._fight._npc_info.get(killer)
            kind = kinfo[1] if kinfo else None
            if kind is None:
                _seen = self._unknown_killers_logged
                if (kinfo[0] if kinfo else killer) not in _seen and len(_seen) < 20:
                    _seen.add(kinfo[0] if kinfo else killer)
                    self._fight.log(f"[fs] DIAG enemy {info[0]} (uuid {victim}) killed by uuid {killer} of unknown NPC kind (unit {kinfo[0] if kinfo else None}, camp {kinfo[2] if kinfo else None})")
                return
            if kind in achievement_rules.KILL_BY_KINDS:
                self._fight.log(f"[fs] enemy {info[0]} (uuid {victim}) killed by NPC kind {kind}: unit {kinfo[0]} (uuid {killer})")
                self._fight.tome._tome_achievement("kills_by_kind_%d" % kind, {1078})
        except Exception as e:
            self._fight.log(f"[fs] enemy-kill attribution failed: {e}")

    # The average share of full health the heroes have left, 1 when none is known; the weekly stage's score uses it.
    def _weekly_hp_ratio(self) -> float:
        ratios = []
        for uuid in self._fight._hero_uuid_to_buddy_id:
            full = self._fight._weekly_hp_max.get(uuid) or 0
            if full > 0:
                ratios.append(max(0.0, min(1.0, float(self._fight._hero_hp.get(uuid, full)) / full)))
        return sum(ratios) / len(ratios) if ratios else 1.0
