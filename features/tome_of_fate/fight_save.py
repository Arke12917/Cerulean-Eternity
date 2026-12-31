# Saving a Tome of Fate run and restoring it for Retry, Checkpoint and resuming.

from typing import Optional
import random
import time

from features.tome_of_fate import fight_data as tome_fight
from features.tome_of_fate import snapshot as tome_snapshot
from features.combat_energy import data as energy
import state_store
from core import seri
from features.achievements import rules as achievement_rules
from features.tome_of_fate import data as tome_data
from features.tome_of_fate import run_data as tome_run_data


# The saving behaviour of a Tome of Fate run.
class TomeSave:
    # Counts `n` towards the achievement `key` and tells the player's game which condition types moved (`cond_types`).
    # A failure is logged and swallowed, as an achievement must never break a run.
    def _tome_achievement(self, key: str, cond_types: set, n: int = 1) -> None:
        try:
            if not self._fight.account_id:
                return
            achievement_rules.bump(self._fight.account_id, key, n)
            gs = self._fight._gate_session()
            if gs is not None:
                gs.achievements.push_progress(set(cond_types))
        except Exception as e:
            self._fight.log(f"[fs] tome achievement {key} failed: {e}")

    # Counts the achievements a cleared run earns from its stats.
    # The stats are the Light Dust gained, rare ornaments, debuff groups held and fragments at their top level.
    # A failure is logged and swallowed, as an achievement must never break a run.
    def _curse_note_run_clear_achievements(self) -> None:
        try:
            gs = self._fight._gate_session()
            groups = {int(tome_fight.DEBUFFS[d]["Group"]) for d in self._curse_ring_debuffs if d in tome_fight.DEBUFFS}
            maxed = 0
            for eq in ((gs.tome_run.state.segments if gs is not None else None) or {}).values():
                rows = tome_run_data.SEGMENT_BRANCHES.get(int(eq.get("branch_id") or 0)) or []
                if rows and int(eq.get("level") or 0) >= max(int(r.get("Lv") or 0) for r in rows):
                    maxed += 1
            stats = {"dust": int(self._curse_run_stats.get("dust", 0)), "rare": int(self._curse_run_stats.get("ornaments", 0)), "groups": groups, "maxfrag": maxed}
            keys = achievement_rules.tome_clear_keys(stats)
            self._fight.log(f"[fs] CURSE_RING run-clear achievements: stats={stats} -> {keys}")
            for k in keys:
                achievement_rules.bump(self._fight.account_id, k)
            if gs is not None:
                gs.achievements.push_progress(set(achievement_rules.TOME_CLEAR))
        except Exception as e:
            self._fight.log(f"[fs] CURSE_RING run-clear achievements failed: {e}")

    # Turns the run's Lost Value into debuffs.
    # Below 0 it drops the newest random debuff and takes back that level's cap.
    # At or above the next level's cap it gains a random debuff of the next group and pays that cap.
    # The fourth debuff also fixes the Lost slot debuff.
    # Gains grant their curse gifts and the stacks are synced, so the game and the server agree on what is held.
    def _curse_ring_settle_debuffs(self) -> None:
        lost_id = tome_fight.DEBUFF_GROUPS.get("MaxLevelBuffId")
        caps = self._lv_caps()
        held = self._curse_ring_debuffs

        # The held debuffs that are not the Lost slot one, which Lost Value does not add or take away.
        def _random_held() -> list:
            return [d for d in held if d != lost_id]

        while self._curse_ring_value < 0:
            rh = _random_held()
            if not rh:
                self._curse_ring_value = 0
                break
            top = rh[-1]
            held.remove(top)
            if len(rh) == tome_fight.DEBUFF_LIMIT and lost_id in held:
                held.remove(lost_id)
            self._curse_ring_value += caps[min(len(rh) - 1, len(caps) - 1)]
            self._fight.log(f"[fs] CURSE_RING value below 0 -> removed debuff {top} "
                     f"curse_value={self._curse_ring_value}")

        gained = 0
        while True:
            rh = _random_held()
            if len(rh) >= tome_fight.DEBUFF_LIMIT:
                break
            cap = caps[min(len(rh), len(caps) - 1)]
            if self._curse_ring_value < cap:
                break
            slot = len(rh) + 1
            rows = [r for r in tome_fight.DEBUFFS.values()
                    if r["Group"] == slot and r["Weight"] > 0 and r["Id"] not in held and r["Id"] != lost_id]
            if not rows:
                break
            pick = random.choice(rows)["Id"]
            self._curse_ring_value -= cap
            held.append(pick)
            gained += 1
            self._tome_achievement("tome_lost", {1156})
            self._fight.log(f"[fs] CURSE_RING overflow -> debuff {pick} (slot {slot}, group {slot}) "
                     f"curse_value={self._curse_ring_value}")
            if len(rh) + 1 == tome_fight.DEBUFF_LIMIT and lost_id is not None and lost_id not in held:
                held.append(lost_id)
                self._tome_achievement("tome_lost", {1156})
                self._fight.log(f"[fs] CURSE_RING 4th debuff -> fixed Lost slot debuff {lost_id}")
        self._curse_ring_last_gain = gained
        if gained:
            self._grant_curse_gifts(gained)
        self._sync_tome_stacks()

    # Whether a quit now leaves a run to continue: a Tome stage with an unsettled run and a saved snapshot of this very stage.
    def _curse_run_resumable(self) -> bool:
        return (self._fight.current_point_id in tome_data.STAGES
                and not self._curse_ring_run_settled and bool(self._fight.account_id)
                and (state_store.get_curse_ring_run_snapshot(self._fight.account_id) or {}).get("episode_id")
                == self._fight.current_point_id)

    # The combo link's final state in the form a snapshot keeps: its stage, child and whether the meter was cleared.
    def _link_snapshot(self) -> dict:
        stage, child, cleared = self._fight.combat._link.final_state()
        return {"stage": stage, "child": child, "meter_cleared": cleared}

    # Saves the run so Retry, Checkpoint and Continue can resume it, tagged with `reason`.
    # It keeps the run's state fields, floor, Light Dust, hero HP, ultimates, combo and link.
    # Nothing is saved outside a Tome stage, or while a Continue has not restored its run yet.
    # Saving then would overwrite the run it is about to restore.
    # A failure is logged and swallowed.
    def _curse_save_snapshot(self, reason) -> None:
        if not self._fight.account_id or self._fight.current_point_id not in tome_data.STAGES:
            return
        if self._fight._run_is_genuine_continue and not self._curse_restored:
            return
        try:
            state = {name: tome_snapshot.encode(getattr(self, name)) for name in tome_snapshot.FIELDS}
            gs = self._fight._gate_session()
            _link = self._link_snapshot()
            snap = {
                "version": 1, "reason": reason, "saved_at": int(time.time()),
                "episode_id": int(self._fight.current_point_id),
                "floor_idx": int(self._curse_ring_floor_idx),
                "light_dust": int(gs.light_dust.amount) if gs is not None else None,
                "gate": tome_snapshot.encode(gs.tome_run.snapshot()) if gs is not None else None,
                "hero_hp": {str(self._fight._hero_uuid_to_buddy_id[u]): hp for u, hp in self._fight._hero_hp.items()
                            if u in self._fight._hero_uuid_to_buddy_id},
                "hero_ult": {str(self._fight._hero_uuid_to_buddy_id[u]): v for u, v in self._fight._energy_ult.items()
                             if u in self._fight._hero_uuid_to_buddy_id},
                "combo": 0.0 if _link["meter_cleared"] else self._fight.combat._energy_combo,
                "link": _link,
                "state": state,
            }
            state_store.set_curse_ring_run_snapshot(self._fight.account_id, snap)
            self._fight.log(f"[fs] CURSE_RING run snapshot saved ({reason}): floor {snap['floor_idx']}, "
                     f"{len(self._curse_ring_owned_abilities)} phrases, "
                     f"{sum(1 for o in self._curse_ring_ornament_slots if o is not None)} ornaments, "
                     f"lost value {self._curse_ring_value}, light dust {snap['light_dust']}, "
                     f"hero HP { {b: round(h, 1) for b, h in snap['hero_hp'].items()} }, "
                     f"ultimate { {b: round(v, 1) for b, v in snap['hero_ult'].items()} }, "
                     f"combo {None if snap['combo'] is None else round(snap['combo'], 1)}, link {snap['link']}")
        except Exception as e:
            self._fight.log(f"[fs] CURSE_RING run snapshot failed ({reason}): {e}")

    # On a Continue, restores the saved hero HP, ultimates, combo and dead heroes before the scene loads.
    # That way the heroes appear with their saved HP.
    # A failure is logged and swallowed.
    def _curse_push_saved_hp_early(self) -> None:
        if (not self._fight._run_is_genuine_continue or not self._fight.account_id
                or self._fight.current_point_id not in tome_data.STAGES):
            return
        try:
            snap = state_store.get_curse_ring_run_snapshot(self._fight.account_id)
            if (snap and snap.get("version") == 1 and snap.get("episode_id") == self._fight.current_point_id):
                gs_state = tome_snapshot.decode((snap.get("state") or {}).get("_curse_ring_dead_heroes"))                     if "_curse_ring_dead_heroes" in (snap.get("state") or {}) else set()
                self._curse_ring_dead_heroes = set(gs_state or ())
                self._curse_restore_hero_hp(snap.get("hero_hp") or {}, snap.get("hero_ult") or {})
                self._fight.combat._energy_combo = snap.get("combo")
                self._curse_link_restore = snap.get("link")
                self._curse_combo_restore_pending = snap.get("combo") is not None
        except Exception as e:
            self._fight.log(f"[fs] CURSE_RING early hero HP push failed: {e}")

    # Restores the heroes' saved HP (`hp_by_buddy`, by buddy id) and ultimates (`ult_by_buddy`).
    # It pushes them as the heroes' starting status.
    # Heroes that died stay at 0 HP.
    # A full ultimate is pushed 1 short and queued for a refresh, so the game's gauge redraws as full.
    def _curse_restore_hero_hp(self, hp_by_buddy: dict, ult_by_buddy: Optional[dict] = None) -> None:
        by_buddy_uuid = {b: u for u, b in self._fight._hero_uuid_to_buddy_id.items()}
        attrs = {}
        for buddy_str, hp in hp_by_buddy.items():
            uuid = by_buddy_uuid.get(int(buddy_str))
            if uuid is None or hp is None:
                continue
            self._fight._hero_hp[uuid] = max(0.0, hp)
            attrs[int(uuid)] = {1: max(0.0, float(hp))}
        for uuid in self._curse_ring_dead_heroes:
            if uuid in self._fight._hero_uuid_to_buddy_id and int(uuid) not in attrs:
                self._fight._hero_hp[uuid] = 0.0
                attrs[int(uuid)] = {1: 0.0}
        for buddy_str, v in (ult_by_buddy or {}).items():
            uuid = by_buddy_uuid.get(int(buddy_str))
            if uuid is None or v is None:
                continue
            v = float(v)
            vmax = self._fight._energy_ult_max.get(uuid, 100.0)
            if v >= energy.FULL_ULT_SHARE * vmax:
                v = vmax
            push_v = v - 1.0 if v >= 1.0 else v
            attrs.setdefault(int(uuid), {})[energy.ULT] = push_v
            self._fight._energy_ult[uuid] = push_v
            if push_v != v:
                self._ult_refresh_pending.add(int(uuid))
        self._fight._attr_sync_locked = True
        if not attrs:
            self._fight.log("[fs] CURSE_RING restore: no hero HP saved, heroes start at full HP")
            return
        self._fight.push("gs2c_hero_status_init", {
            "pack_info": seri.pack({"hero_base_attrs": attrs})})
        self._fight.log(f"[fs] CURSE_RING restore pushed hero HP and ultimate (gs2c_hero_status_init): "
                 f"{ {u: {k: round(v, 1) for k, v in a.items()} for u, a in attrs.items()} }")

    # Restores the saved combo meter by casting the magics that add up to it.
    # It holds the combo link first when it was charging in stage two.
    def _curse_restore_combo(self) -> None:
        if not self._curse_combo_restore_pending or self._fight.combat._energy_combo is None:
            return
        self._curse_combo_restore_pending = False
        target = int(round(self._fight.combat._energy_combo))
        link = self._curse_link_restore or {}
        pct = target / energy.DEFAULT_COMBO_MAX
        if (link.get("stage") == energy.STAGE_TWO and link.get("child") == energy.CHARGING
                and energy.LINK_LOW_SHARE < pct <= energy.LINK_FULL_SHARE):
            self._fight.push("gs2c_call_scene", {
                "method": "cast_magic",
                "pack_args": seri.pack(energy.GOD_UUID, energy.GOD_UUID, energy.LINK_HOLD_MAGIC, 1)})
            self._fight.combat._link.hold = True
            self._fight.log(f"[fs] CURSE_RING link restore: stage TWO charging held with marker {energy.LINK_HOLD_MAGIC}")
        base, base_magic, base_level = next((b for b in self._fight._COMBO_BASES if b[0] <= target), self._fight._COMBO_BASES[-1])
        casts = [(base_magic, base_level)]
        rest = target - base
        for step, magic in self._fight._COMBO_STEPS:
            n, rest = divmod(rest, step)
            casts += [(magic, 1)] * n
        for magic_id, level in casts:
            self._fight.push("gs2c_call_scene", {
                "method": "cast_magic",
                "pack_args": seri.pack(energy.GOD_UUID, energy.GOD_UUID, int(magic_id), int(level))})
        self._fight.log(f"[fs] CURSE_RING combo restore: target {target}, base {base}, {len(casts)} cast(s)")

    # Casts the ultimate refresh magic on each hero whose ultimate was pushed short, so the game's gauge shows it full.
    # A hero that died and was not revived gets its missing point back instead, as it cannot cast.
    def _curse_refresh_ultimate(self) -> None:
        self._ult_refresh_due_at = None
        pending, self._ult_refresh_pending = self._ult_refresh_pending, set()
        for uuid in sorted(pending):
            if uuid in self._fight._died_hero_uuids and uuid not in self._fight._revived_hero_uuids:
                self._fight._energy_ult[uuid] = self._fight._energy_ult.get(uuid, 0.0) + 1.0
                continue
            self._fight.push("gs2c_call_scene", {
                "method": "cast_magic",
                "pack_args": seri.pack(int(uuid), int(uuid), self._fight._ULT_REFRESH_MAGIC, 1)})
        if pending:
            self._fight.log(f"[fs] CURSE_RING ultimate refresh cast on {sorted(pending)} (HUD redraw)")

    # Casts the magics of the run again after a restore.
    # They are the ornament and fragment effects, every phrase at its grade and the combo.
    def _curse_recast_magics(self) -> None:
        self._equation_magic_applied: dict = {}
        heroes = list(self._fight._hero_uuid_to_buddy_id.keys())
        self._fight.log(f"[fs] CURSE_RING restore re-casting {len(self._curse_ring_owned_abilities)} phrase "
                 f"magic(s), the ornament and fragment magics; heroes known={heroes}, "
                 f"active={self._fight._active_hero_uuid}")
        self._sync_slot_effects()
        for aid, grade in self._curse_ring_owned_abilities.items():
            self._cast_phrase_grade_magic(aid, grade)
        self._sync_equation_magics()
        self._curse_restore_combo()

    # Starts a quick-clear stage from the player's saved build.
    # It restores the phrases, ornaments, fragments, Lost Value, debuffs and hero HP, and notes the Light Dust the stage starts with.
    # The Light Dust is set when floor 1 is set up, which is after this, so it is only kept here.
    # Returns whether it seeded; it does so once, and only for a quick stage.
    # A failure is logged and ends it with no seeding.
    def _curse_seed_quick_build(self) -> bool:
        if self._curse_quick_seeded or not self._fight.account_id:
            return False
        gs = self._fight._gate_session()
        quick = gs.tome_run.state.quick if gs is not None else None
        info = tome_data.STAGES.get(self._fight.current_point_id)
        if not quick or not info or info["config_id"] not in tome_data.QUICK_RING_IDS:
            return False
        self._curse_quick_seeded = True
        f = quick["file"]
        try:
            for a in f.get("ability_list") or []:
                aid, grade = int(a["id"]), int(a["level"])
                cfg = tome_fight.PHRASES.get(aid)
                if cfg is None:
                    continue
                if cfg["Sect"] not in self._curse_ring_sect_order:
                    self._curse_ring_sect_order.append(cfg["Sect"])
                self._curse_ring_owned_abilities[aid] = grade
            for pos, oid in enumerate((f.get("ornament_list") or [])[:tome_fight.ORNAMENT_SLOTS], start=1):
                self._curse_ring_ornament_slots[pos - 1] = int(oid)
                self._fight.push("gs2c_update_ornaments_pos_data", {
                    "ornaments_data": {"id": pos, "item_id": int(oid), "entry_list": [], "source": "curse_ring", "is_break": False}})
            counts: dict = {}
            for aid in self._curse_ring_owned_abilities:
                sect = tome_fight.PHRASES[aid]["Sect"]
                counts[sect] = counts.get(sect, 0) + 1
            equations = {int(e["id"]): {"branch_id": int(e.get("branch_id") or 0), "level": int(e.get("level") or 1)}
                         for e in f.get("equation_list") or []}
            gs.tome_run.restore({"school": f.get("sect"), "equation_drop": None, "equation_pushed": True,
                                        "equations": equations, "next_equation_uuid": len(equations) + 1,
                                        "phrase_counts": counts, "floor_idx": 1})
            self._curse_ring_value = int(f.get("lost_value") or 0)
            self._curse_ring_debuffs = [int(d) for d in (f.get("debuff_list") or [])]
            if f.get("light_dust") is not None:
                self._curse_quick_light_dust = int(f["light_dust"])
            if f.get("hero_hp"):
                self._curse_restore_hero_hp({str(k): v for k, v in f["hero_hp"].items()})
            self._push_battle_buffs()
            self._curse_recast_pending = True
        except Exception as e:
            self._fight.log(f"[fs] CURSE_RING quick fight build seeding failed: {e}")
            return False
        self._fight.log(f"[fs] CURSE_RING quick fight build seeded from save slot {quick.get('slot')}: {len(self._curse_ring_owned_abilities)} phrases, "
                 f"{sum(1 for o in self._curse_ring_ornament_slots if o is not None)} ornaments, {len(equations)} fragments, school {f.get('sect')}")
        return True

    # On a Continue, restores the run from its saved snapshot.
    # It restores the state fields, the gate's run, Light Dust, ornaments and stage skill.
    # Returns whether it restored; it runs once per connection, and a stage with no snapshot of its own starts fresh.
    def _curse_restore_snapshot(self):
        if self._curse_restore_done:
            return self._curse_restored
        self._curse_restore_done = True
        if not self._fight._run_is_genuine_continue or not self._fight.account_id:
            return False
        snap = state_store.get_curse_ring_run_snapshot(self._fight.account_id)
        if (not snap or snap.get("version") != 1
                or snap.get("episode_id") != self._fight.current_point_id):
            self._fight.log("[fs] CURSE_RING Continue: no usable run snapshot, the floor starts fresh")
            return False
        try:
            for name in tome_snapshot.FIELDS:
                if name not in snap["state"]:
                    self._fight.log(f"[fs] CURSE_RING restore: snapshot has no {name}, left at its fresh value")
                    continue
                setattr(self, name, tome_snapshot.decode(snap["state"][name]))
            self._curse_ring_magic_on = {}
            self._stat_magics_applied = {}
            self._curse_ring_tome_applied = None
            self._ld_law_applied = None
            self._ld_backup_applied = None
            self._curse_ring_enemy_uuids = set()
            gs = self._fight._gate_session()
            if gs is not None and snap.get("gate"):
                gs.tome_run.restore(tome_snapshot.decode(snap["gate"]))
            if snap.get("light_dust") is not None:
                self._light_dust_set(snap["light_dust"])
            for pos, oid in enumerate(self._curse_ring_ornament_slots, start=1):
                if oid is None:
                    continue
                self._fight.push("gs2c_update_ornaments_pos_data", {
                    "ornaments_data": {"id": pos, "item_id": oid, "entry_list": [],
                    "source": "curse_ring",
                    "is_break": pos in self._curse_ring_broken_slots}})
            if self._curse_ring_stage_skill is not None and self._curse_ring_stage_school is not None:
                self._fight.squad._grant_stage_skill(int(self._curse_ring_stage_school))
            self._push_battle_buffs()
            self._curse_recast_pending = True
        except Exception as e:
            self._fight.log(f"[fs] CURSE_RING run restore failed: {e}")
            return False
        self._curse_restored = True
        self._fight.log(f"[fs] CURSE_RING run restored from the {snap.get('reason')} snapshot: floor "
                 f"{self._curse_ring_floor_idx}, {len(self._curse_ring_owned_abilities)} phrases, "
                 f"{sum(1 for o in self._curse_ring_ornament_slots if o is not None)} ornaments, "
                 f"lost value {self._curse_ring_value}, light dust {snap.get('light_dust')}, "
                 f"{len(self._curse_ring_live_cards or [])} cards left")
        return True
