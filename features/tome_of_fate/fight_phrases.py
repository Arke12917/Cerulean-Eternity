# The phrases of a Tome of Fate run: offers, picks, upgrades and reforging.

import random

from features.tome_of_fate import fight_data as tome_fight, offers as tome_offers
import test_rig
from core import seri
from features.tome_of_fate import data as tome_data
from features.tome_of_fate import run_data as tome_run_data
from core.router import Request


# The phrase behaviour of a Tome of Fate run.
class TomePhrases:
    # The schools and phrases the run holds in the form the game shows.
    # The stage's own school comes first as the main school, and the rest, in the order they were met, are sub schools.
    def _build_sect_module(self) -> list:
        by_sect: dict = {}
        for aid, grade in self._curse_ring_owned_abilities.items():
            sect_id = tome_fight.PHRASES[aid]["Sect"]
            by_sect.setdefault(sect_id, []).append({"ability_id": aid, "ability_grade": grade})
        order = [self._curse_ring_stage_school] if self._curse_ring_stage_school is not None else []
        order += [sid for sid in self._curse_ring_sect_order if sid not in order]
        out = []
        for sect_id in order:
            if sect_id not in by_sect and sect_id != self._curse_ring_stage_school:
                continue
            sect_type = tome_fight.MAIN_SCHOOL if sect_id == order[0] else tome_fight.SUB_SCHOOL
            out.append({"sect_id": sect_id, "sect_type": sect_type,
                        "sect_ability": by_sect.get(sect_id, [])})
        return out

    # The bonus of the owned type 49 buffs for each id in their second argument, which the phrase offers use.
    # It adds up their third arguments.
    def _phrase_grant_sect_bonus(self) -> dict:
        bonus: dict = {}
        for args in self._owned_buff_args(49):
            if len(args) >= 3 and args[1] and args[2]:
                bonus[int(args[1])] = bonus.get(int(args[1]), 0) + int(args[2])
        return bonus

    # Swaps each owned phrase of `ability_ids` for another of the same school from the pool of its quality.
    # It keeps its grade, up to the new one's maximum.
    # Returns 0 when done, 1 for an invalid request (nothing is changed) and 2 when the reforges would pass the stage's limit.
    def _curse_reforge(self, ability_ids: list) -> int:
        info = tome_data.STAGES.get(self._fight.current_point_id)
        ids = [int(a) for a in ability_ids]
        if not info or not ids or len(set(ids)) != len(ids):
            return 1
        limit = int(info.get("remodeling_count") or 0)
        if self._curse_ring_remodel_used + len(ids) > limit:
            self._fight.log(f"[fs] CURSE_RING reforge refused: {self._curse_ring_remodel_used} used of {limit}, asked {len(ids)}")
            return 2
        if any(a not in self._curse_ring_owned_abilities or a not in tome_fight.PHRASES for a in ids):
            return 1
        drops = info.get("refresh_ability_drop_ids") or []
        taken = set(self._curse_ring_owned_abilities)
        plan = []
        for aid in ids:
            new = self._reforge_pick(aid, drops, taken)
            if new is None:
                return 1
            taken.add(new)
            grade = min(self._curse_ring_owned_abilities[aid], tome_fight.PHRASES[new].get("MaxGrade", self._curse_ring_owned_abilities[aid]))
            plan.append((aid, new, grade))
        heroes = list(self._fight._hero_uuid_to_buddy_id.keys()) or [self._fight.hero_uuid or 1]
        for old, new, grade in plan:
            self._reforge_one(old, new, grade, heroes)
        self._curse_ring_remodel_used += len(ids)
        self._curse_save_snapshot("reforge")
        return 0

    # The phrase that replaces the owned phrase `aid`, drawn from the pool of its quality in `drops`, or None when there is none.
    # `taken` holds the phrases already owned or chosen, which are not offered again, and the school stays the same.
    def _reforge_pick(self, aid, drops, taken):
        cfg = tome_fight.PHRASES[aid]
        quality = int(cfg.get("Quality") or 1)
        pool = tome_fight.PHRASE_DROPS.get(drops[quality - 1]) if 1 <= quality <= len(drops) else None
        if not pool:
            self._fight.log(f"[fs] CURSE_RING reforge of {aid}: no phrase pool for quality {quality} (drops {drops})")
            return None
        sect_w = {int(s): int(w) for s, w in pool.get("SectWeigh") or []}
        qual_w = {int(q): int(w) for q, w in pool.get("QualityWeigh") or []}
        cands = [a for a, c in tome_fight.PHRASES.items()
                 if a not in taken and c.get("Sect") == cfg.get("Sect")
                 and sect_w.get(c.get("Sect"), 0) > 0 and qual_w.get(c.get("Quality"), 0) > 0]
        if not cands:
            self._fight.log(f"[fs] CURSE_RING reforge of {aid}: no other phrase of school {cfg.get('Sect')} in the quality {quality} pool")
            return None
        return random.choice(sorted(cands))

    # Swaps the owned phrase `old` for `new` at `grade`: aborts the old phrase's magic on `heroes`, grants the new and saves it.
    def _reforge_one(self, old: int, new: int, grade: int, heroes: list) -> None:
        old_grade = self._curse_ring_owned_abilities.pop(old)
        row = next((r for r in tome_fight.PHRASE_UPGRADES.get(old, []) if r.get("Grade") == old_grade), None)
        if row and row.get("magic"):
            for huid in heroes:
                try:
                    self._fight.push("gs2c_call_scene", {
                        "method": "abort_magic_by_id", "pack_args": seri.pack(int(huid), int(row["magic"]))})
                except Exception as e:
                    self._fight.log(f"[fs] CURSE_RING reforge abort magic={row['magic']} hero={huid} failed: {e}")
        self._direct_grant_phrase(new, grade, "reforge")
        self._fight.log(f"[fs] CURSE_RING reforge: phrase {old} (grade {old_grade}) -> {new} (grade {grade})")
        _gs = self._fight._gate_session()
        if _gs is not None:
            try:
                _gs.tome_saves.reforge(_gs.tome_run.state.quick, old, new, grade)
            except Exception as e:
                self._fight.log(f"[fs] CURSE_RING reforge save rewrite failed: {e}")

    # Gives the phrase `aid` at `grade` at once, with no offer, from `source`.
    # It records the phrase, tells the game the schools and the phrase, casts its magic and refreshes the study cards.
    def _direct_grant_phrase(self, aid: int, grade: int, source: str) -> None:
        self._curse_ring_grant_ability(aid, grade)
        self._fight.push("gs2c_update_sect_data", {
            "sect_module": self._build_sect_module()})
        self._fight.push("gs2c_update_ability_data", {
            "ability_data": {"ability_id": aid, "ability_grade": grade},
            "update_reason": tome_fight.PHRASES_ADDED})
        self._cast_phrase_grade_magic(aid, grade)
        self._refresh_study_cards()
        self._fight.log(f"[fs] CURSE_RING phrase {aid} granted directly (grade {grade}) via {source}")

    # Raises `n` random phrases that can still go up by one grade, from `source`.
    # It tells the game and casts each new grade's magic.
    def _upgrade_random_phrases(self, n: int, source: str) -> None:
        cands = tome_offers.upgradable_phrases(self._curse_ring_owned_abilities)
        picks = random.sample(cands, min(int(n), len(cands)))
        for aid in picks:
            cur = self._curse_ring_owned_abilities[aid]
            new = min(cur + 1, tome_fight.PHRASES[aid].get("MaxGrade", cur + 1))
            self._curse_ring_owned_abilities[aid] = new
            self._fight.push("gs2c_update_ability_data", {
                "ability_data": {"ability_id": aid, "ability_grade": new},
                "update_reason": 2})
            self._cast_phrase_grade_magic(aid, new)
        if picks:
            self._refresh_study_cards()
        self._fight.log(f"[fs] CURSE_RING {source}: upgraded phrases {picks} (asked {n})")

    # Gives the phrases the pool `pool_id` offers, all at once with no choice, from `source`, and returns how many.
    # The pick favours the run's school.
    def _grant_phrases_from_pool(self, pool_id: int, source: str) -> int:
        _gs = self._fight._gate_session()
        _school = _gs.tome_run.state.school if _gs is not None else None
        offer = tome_offers.phrase_offer(pool_id, (self._fight.current_point_id, pool_id,
                                               self._curse_ring_next_drop_uuid),
                                     self._curse_ring_owned_abilities,
                                     school=_school, boost=tome_fight.SCHOOL_BOOST)
        self._curse_ring_next_drop_uuid += 1
        for o in offer:
            self._direct_grant_phrase(o["id"], o["grade"], source)
        return len(offer)

    # Casts the magic of the phrase `ability_id` at `grade` on every hero, which is what makes the phrase work in the fight.
    # A grade with no magic is skipped. Casting also brings the stat ornaments up to date, as they count phrases.
    def _cast_phrase_grade_magic(self, ability_id: int, grade: int) -> None:
        row = next((r for r in tome_fight.PHRASE_UPGRADES.get(ability_id, []) if r.get("Grade") == grade), None)
        if row is None or not row.get("magic"):
            self._fight.log(f"[fs] PHRASE CAST ability={ability_id} grade={grade}: no magic row, skipped")
            return
        magic_id = int(row["magic"])
        self._sync_stat_ornaments()
        hero_uuids = list(self._fight._hero_uuid_to_buddy_id.keys()) or [self._fight.hero_uuid or 1]
        for huid in hero_uuids:
            try:
                pack_args = seri.pack(int(huid), int(huid), magic_id, int(grade))
                self._fight.push("gs2c_call_scene", {
                    "method": "cast_magic", "pack_args": pack_args})
            except Exception as e:
                self._fight.log(f"[fs] PHRASE CAST magic={magic_id} hero={huid} failed: {e}")
        self._fight.log(f"[fs] PHRASE CAST ability={ability_id} magic={magic_id} level={grade} "
                 f"-> {len(hero_uuids)} hero(es)")

    # Sends the rest cards again that hold a random-upgrade option, since what they can upgrade changed with the phrases held.
    def _refresh_study_cards(self) -> None:
        if not self._curse_ring_live_cards:
            return
        for pos, c in enumerate(self._curse_ring_floor_cards(), start=1):
            if c["id"] not in self._curse_ring_live_cards:
                continue
            state = self._curse_ring_card_recup.get(c["id"])
            if not state or not any(
                    (tome_fight.RECUPERATION_OPTIONS.get(rid) or {}).get("Type") == tome_fight.REST_UPGRADE_RANDOM
                    for rid in state["options"]):
                continue
            self._fight.push("gs2c_update_recuperation_data", {
                "card_data": {"id": c["id"], "index": pos,
                "recuperation_data": self._build_recuperation_card_data(c["id"])},
                })

    # Unlocks the compendium entry of `item_type` and `item_id` (1 phrase, 2 ornament) on the gate session.
    # A failure is logged and swallowed.
    def _unlock_illustrated(self, item_type: int, item_id: int) -> None:
        gs = self._fight._gate_session()
        if gs is None:
            return
        try:
            gs.tome_course.unlock_album_entry(item_type, item_id)
        except Exception as e:
            self._fight.log(f"[fs] compendium unlock ({item_type}, {item_id}) failed: {e}")

    # Records that the run holds the phrase `ability_id` at `grade`, unlocks its compendium entry and notes its school.
    # Then it brings the fragments up to date.
    def _curse_ring_grant_ability(self, ability_id: int, grade: int) -> None:
        cfg = tome_fight.PHRASES.get(ability_id)
        if cfg is None:
            return
        self._unlock_illustrated(1, ability_id)
        sect_id = cfg["Sect"]
        if sect_id not in self._curse_ring_sect_order:
            self._curse_ring_sect_order.append(sect_id)
        self._curse_ring_owned_abilities[ability_id] = grade
        self._sync_equation_levels()

    # Tells the gate's run how many phrases of each school are held, so its fragments level up.
    # Then it recasts the fragment magics.
    def _sync_equation_levels(self) -> None:
        counts: dict = {}
        for aid in self._curse_ring_owned_abilities:
            sect = tome_fight.PHRASES[aid]["Sect"]
            counts[sect] = counts.get(sect, 0) + 1
        gs = self._fight._gate_session()
        if gs is not None:
            gs.tome_run.sync_segment_levels(counts)
        self._sync_equation_magics()

    # Makes the fragments' magics match their levels.
    # It aborts those that changed or whose hero changed and casts the new ones on the active hero.
    def _sync_equation_magics(self) -> None:
        gs = self._fight._gate_session()
        if gs is None:
            return
        applied = getattr(self, "_equation_magic_applied", {})
        want = {}
        for eq_id, eq in gs.tome_run.state.segments.items():
            cfg = tome_run_data.SEGMENTS.get(eq_id) or {}
            mid = int(cfg.get("MagicId") or 0)
            if mid:
                want[eq_id] = (mid, int(eq["level"]), int(eq.get("branch_id") or 0))
        target = int(self._fight._active_hero_uuid or self._fight.hero_uuid or 0)
        old_target = getattr(self, "_equation_magic_target", target)
        for eq_id, (mid, lvl, _branch) in applied.items():
            if want.get(eq_id) != (mid, lvl, _branch) or old_target != target:
                self._fight.push("gs2c_call_scene", {
                    "method": "abort_magic_by_id", "pack_args": seri.pack(old_target, int(mid))})
        for eq_id, (mid, lvl, branch) in want.items():
            if applied.get(eq_id) != (mid, lvl, branch) or old_target != target:
                self._fight.push("gs2c_call_scene", {
                    "method": "cast_magic", "pack_args": seri.pack(target, target, int(mid), max(1, lvl))})
                self._fight.log(f"[fs] CURSE_RING segment {eq_id} magic {mid} at fragment level {lvl} branch {branch} "
                         f"(cast level {max(1, lvl)}) on active hero uuid {target}")
        self._equation_magic_target = target
        self._equation_magic_applied = want

    # Finishes removing the card `card_id` from the board once nothing is left to pick on it: sends the removal and saves the run.
    # Debuff changes that waited for it are sent now, and the door opens when no card is left.
    def _curse_ring_finish_removal(self, card_id: int) -> None:
        pending = self._curse_ring_pending_removal
        if not pending or pending["card"] != card_id:
            return
        if card_id in self._curse_ring_card_offers or card_id in self._curse_ring_card_ornaments:
            return
        self._curse_ring_pending_removal = None
        self._curse_ring_live_cards.pop(pending["pos"] - 1)
        if pending["partner_id"] is not None:
            self._curse_ring_live_cards.remove(pending["partner_id"])
        self._fight.push("gs2c_curse_remove_card", pending["body"])
        self._fight.log(f"[fs] CURSE_RING card {card_id} removed from the board (pos {pending['pos']})")
        self._curse_save_snapshot("card_cleared")
        if self._curse_ring_value_pending:
            self._curse_ring_value_pending = False
            self._curse_ring_push_debuffs = None
            self._fight.push("gs2c_curse_update_value_and_debuff", {
                "curse_value": self._curse_ring_value,
                "curse_debuff_list": list(self._curse_ring_debuffs), "invalid_debuff_indexs": [],
                })
        if not self._curse_ring_live_cards:
            self._curse_ring_open_door()

    # Refreshes the phrase offer in `data` for `tag` and returns whether it did.
    # Free refreshes go first, a paid one costs Light Dust and none is left past the pool's limit.
    # The new offer is picked by a hash of the refresh counts, so repeating a state shows the same offer.
    def _roll_offer_refresh(self, data: dict, tag) -> bool:
        pool = tome_fight.PHRASE_DROPS.get(data["drop_id"]) or {}
        paid = data["ability_refresh_cnt"]
        free_left = data.get("discount_refresh", 0)
        refresh_max = int(pool.get("RefreshCnt") or 0)
        if refresh_max - paid + free_left <= 0:
            self._fight.log(f"[fs] {tag}: no refreshes left (paid {paid}/{refresh_max}, free {free_left})")
            return False
        free = free_left > 0
        cost = 0 if free else int(pool.get("CostCount") or 0)
        is_dust = int(pool.get("CostItem") or 0) == tome_data.LIGHT_DUST_ITEM
        if is_dust and cost > 0 and self._light_dust_spendable() < cost:
            self._fight.log(f"[fs] {tag}: needs {cost} Light Dust, has {self._light_dust_spendable()} (with IOU)")
            return False
        post_paid = paid if free else paid + 1
        post_free = free_left - 1 if free else 0
        new_offer = self._ability_offer_for(data["drop_id"], (self._fight.current_point_id, data["drop_id"],
                                                              data["uuid"], post_paid, post_free))
        if not new_offer:
            self._fight.log(f"[fs] {tag}: no candidates left")
            return False
        if is_dust and cost > 0:
            self._spend_light_dust(cost)
        data["ability_drop"] = new_offer
        data["ability_refresh_cnt"] = post_paid
        data["discount_refresh"] = post_free
        self._fight.log(f"[fs] {tag}: refreshed (paid {post_paid}/{refresh_max}, free left {post_free}) "
                 f"cost={cost} free={free} offer={new_offer}")
        return True

    # The free refreshes of a phrase pool: the sum of the owned type 46 buffs, and none when the pool cannot be refreshed.
    def _chess_free_refresh(self, drop_id: int) -> int:
        if int((tome_fight.PHRASE_DROPS.get(drop_id) or {}).get("RefreshCnt") or 0) <= 0:
            return 0
        return sum(int(a[0] or 0) for a in self._owned_buff_args(46) if a)

    # When a type 59 ornament is picked, grants the curse gifts the last debuffs gained were owed, and forgets them.
    def _gift_pick_catchup(self, oid: int) -> None:
        if self._ornament_row(oid).get("Type") != 59:
            return
        gained, self._curse_ring_last_gain = self._curse_ring_last_gain, 0
        if gained:
            self._grant_curse_gifts(gained)

    # Places `gained` times as many ornaments of pool 2 as there are owned type 59 ornaments (the Gift of the Corrupted Eye).
    # That is one for each debuff gained.
    def _grant_curse_gifts(self, gained: int) -> None:
        copies = len(self._owned_buff_args(59))
        if not copies:
            return
        for i in range(gained * copies):
            oid = self._random_pool_ornament(2, (self._curse_ring_fight_round, len(self._curse_ring_debuffs), i))
            if oid is None:
                self._fight.log("[fs] CURSE_RING Gift of the Corrupted Eye: no pool-2 ornament left")
                continue
            self._place_ornament(oid, "curse_ring")
            self._fight.log(f"[fs] CURSE_RING Gift of the Corrupted Eye granted ornament {oid}")

    # Raises the stage skill one level, at most to level 3, once the leader of floor `floor_idx` is cleared, and tells the game.
    def _curse_ring_check_stage_upgrade(self, floor_idx: int) -> None:
        if self._curse_ring_stage_skill is None:
            return
        target = min(int(floor_idx) + 1, 3)
        if target <= self._curse_ring_stage_level:
            return
        self._curse_ring_stage_level = target
        self._fight.squad._push_scene_skill(self._curse_ring_stage_skill, target)
        self._fight.log(f"[fs] CURSE_RING stage skill {self._curse_ring_stage_skill} upgraded to lv {target} (floor {floor_idx} leader cleared)")

    # Answers the three fragment requests, which differ only in what they ask of the gate's run.
    # They pick a fragment, refresh the offered ones or pick a branch.
    # It answers 2 when no gate session is live.
    # A picked fragment's magic is cast, and the test rig may queue a start level for it.
    def _on_curse_select_equation(self, request: Request) -> None:
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        body = body or {}
        gs = self._fight._gate_session()
        if gs is None:
            _resp = {"errcode": 2}
        elif proto_name == "c2gs_curse_select_equation":
            _picked = None
            _group = None
            _drop = gs.tome_run.state.offer or {}
            _eqs = _drop.get("drop_equations") or []
            _idx = body.get("index")
            if _drop.get("uuid") == body.get("equation_drop_uuid") and 1 <= (_idx or 0) <= len(_eqs):
                _picked = _eqs[_idx - 1]
                _group = _drop.get("group_id")
            _resp = {"errcode": gs.tome_run.select_segment(
                body.get("equation_drop_uuid"), body.get("index"))}
            if _resp["errcode"] == 0 and _picked is not None:
                _rig_level = test_rig.fragment_start_level()
                if _rig_level:
                    self._fight._rig_pending_fragment_level = (_picked, _rig_level, test_rig.fragment_path_index() or 0)
                    self._fight.log(f"[fs] TEST RIG segment {_picked} level {_rig_level} queued for the next scene ready")
                self._sync_equation_magics()
        elif proto_name == "c2gs_curse_refresh_equation":
            _err, _drop = gs.tome_run.refresh_segments(body.get("equation_drop_uuid"))
            _resp = {"errcode": _err, "equation_drop": _drop or gs.tome_run.state.offer or {}}
            if _drop is not None:
                self._fight.push("gs2c_curse_equation_drop_update", {"equation_drop": _drop})
        else:
            _resp = {"errcode": gs.tome_run.select_branch(
                body.get("equation_id"), body.get("equation_branch_id"))}
            self._sync_equation_magics()
        if session_id is not None:
            self._fight.send_reply(proto_name, session_id, _resp, proto_id)
        return

    # Answers the player opening a card of the board.
    # On a Tome stage it syncs the Lost Value once after a restore and saves the run.
    # It also applies the card's entry level, break rolls, Light Dust and task counts.
    def _on_curse_try_select_card(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        card_index = body.get("card_index") if body else None
        self._fight.log(f"[fs] c2gs_curse_try_select_card card_index={card_index} "
                 f"point_id={self._fight.current_point_id}")
        if tome_data.STAGES.get(self._fight.current_point_id) is not None:
            if (self._curse_quick_seeded or self._curse_restored) and not self._curse_before_fight_synced:
                self._curse_before_fight_synced = True
                self._fight.push("gs2c_curse_update_value_and_debuff", {
                    "curse_value": self._curse_ring_value,
                    "curse_debuff_list": list(self._curse_ring_debuffs), "invalid_debuff_indexs": []})
                self._fight.log(f"[fs] CURSE_RING board Lost Value update at the first card select: value {self._curse_ring_value}, "
                         f"debuffs {self._curse_ring_debuffs}")
            self._curse_save_snapshot("pre_card")
            _entry_id = self._curse_ring_card_id(card_index)
            _entry_cfg = next((c for c in self._curse_ring_floor_cards() if c["id"] == _entry_id), None)
            if _entry_cfg is not None:
                self._apply_card_entry_lv(_entry_id, _entry_cfg["type"])
                self._apply_break_rolls(_entry_id)
                self._card_select_light_dust(_entry_cfg["type"])
                self._curse_ring_fight_damaged = False
                self._curse_task_count(f"open_card:{_entry_cfg['type']}")
        if session_id is not None:
            self._fight.send_reply("c2gs_curse_try_select_card", session_id, {"errcode": 0}, proto_id)
        return

    # Answers the game's report of Lost Value added in a fight.
    # On a Tome stage it adds the value, settles the debuffs and tells the game the new value.
    def _on_report_fight_add_curse(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        add = int((body or {}).get("add_curse_val") or 0)
        if add > 0 and tome_data.STAGES.get(self._fight.current_point_id) is not None:
            self._curse_ring_value += add
            self._curse_ring_settle_debuffs()
            self._fight.push("gs2c_curse_update_value_and_debuff", {
                          "curse_value": self._curse_ring_value,
                          "curse_debuff_list": list(self._curse_ring_debuffs), "invalid_debuff_indexs": [],
                      })
            self._fight.log(f"[fs] c2gs_report_fight_add_curse +{add} -> curse_value={self._curse_ring_value} "
                     f"debuffs={self._curse_ring_debuffs}")
        if session_id is not None:
            self._fight.send_reply("c2gs_report_fight_add_curse", session_id, {"errcode": 0}, proto_id)
        return

    # Answers the player's pick of a phrase from a card's offer: grants it, tells the game and finishes removing the card.
    # A pick with no matching offer is answered as done with nothing changed.
    def _on_mosaic_ability_by_drop(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        ability_index = body.get("ability_index") if body else None
        card = self._curse_ring_offer_card
        data = self._curse_ring_card_offers.get(card) if card is not None else None
        picked_card = None
        if data is None or not isinstance(ability_index, int) or not 1 <= ability_index <= len(data["ability_drop"]):
            self._fight.log(f"[fs] c2gs_mosaic_ability_by_drop index={ability_index} -- no matching card offer, ack'd as no-op")
            drop_data = {"ability_drop": [], "ability_refresh_cnt": 0, "discount_refresh": 0,
                         "discount_value": 0.0, "drop_id": 0, "uuid": 0}
        else:
            picked_card = card
            chosen = data["ability_drop"][ability_index - 1]
            self._curse_ring_grant_ability(chosen["id"], chosen["grade"])
            self._fight.push("gs2c_update_sect_data", {
                "sect_module": self._build_sect_module()})
            self._fight.push("gs2c_update_ability_data", {
                "ability_data": {"ability_id": chosen["id"], "ability_grade": chosen["grade"]},
                "update_reason": tome_fight.PHRASES_ADDED})
            self._cast_phrase_grade_magic(chosen["id"], chosen["grade"])
            self._refresh_study_cards()
            self._curse_ring_card_offers.pop(card, None)
            self._curse_ring_offer_card = None
            drop_data = {"ability_drop": [], "ability_refresh_cnt": 0, "discount_refresh": 0,
                         "discount_value": 0.0, "drop_id": data["drop_id"], "uuid": data["uuid"]}
            self._fight.log(f"[fs] card offer picked: ability {chosen['id']} (grade {chosen['grade']})")
        if session_id is not None:
            self._fight.send_reply("c2gs_mosaic_ability_by_drop", session_id, {"errcode": 0, "ability_drop_data": drop_data}, proto_id)
        if picked_card is not None:
            self._curse_ring_finish_removal(picked_card)
        return

    # Answers a request to reforge phrases with the result of the reforge and how many reforges the run has used.
    def _on_battle_curse_repeat_ability(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        err = self._curse_reforge((body or {}).get("ability_ids") or [])
        if session_id is not None:
            self._fight.send_reply("c2gs_battle_curse_repeat_ability", session_id, {"errcode": err, "remoduling_count": self._curse_ring_remodel_used}, proto_id)
        return

    # Answers a request to refresh the phrase offer on the open card, pushing the board again when it was refreshed.
    def _on_refresh_ability_drop_list(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        card = self._curse_ring_offer_card
        data = self._curse_ring_card_offers.get(card) if card is not None else None
        if data is not None and self._roll_offer_refresh(data, "card offer refresh"):
            self._push_curse_data()
        if session_id is not None:
            self._fight.send_reply("c2gs_refresh_ability_drop_list", session_id, {"errcode": 0}, proto_id)
        return

    # Answers the game picking up a Light Dust drop; the amount was credited when the drop was sent, so this only logs it.
    def _on_pick_up_drop(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        uuid = body.get("uuid") if body else None
        amount = self._curse_ring_pending_pickups.pop(uuid, None)
        if amount is not None:
            self._fight.log(f"[fs] c2gs_pick_up_drop uuid={uuid}: {amount} Light Dust already credited -> {self._light_dust()}")
        if session_id is not None:
            self._fight.send_reply("c2gs_pick_up_drop", session_id, {"errcode": 0}, proto_id)
        return

    # Answers the game's request to remove a buff, which changes nothing here.
    def _on_remove_buff(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        if session_id is not None:
            self._fight.send_reply("c2gs_remove_buff", session_id, {"errcode": 0}, proto_id)
        return

    # Answers a request to refresh a phrase drop that was offered outside a card, with its new offer.
    # A drop that is not open is answered as done with an empty offer.
    def _on_flush_buff_ability_drop(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        uuid = body.get("uuid") if body else None
        data = self._curse_ring_pending_drops.get(uuid)
        if data is None:
            self._fight.log(f"[fs] c2gs_flush_buff_ability_drop uuid={uuid} -- no open offer, ack'd as no-op")
            drop_data = {"ability_drop": [], "ability_refresh_cnt": 0, "discount_refresh": 0,
                         "discount_value": 0.0, "drop_id": 0, "uuid": uuid or 0}
        else:
            self._roll_offer_refresh(data, f"refresh uuid={uuid}")
            drop_data = self._uuid_drop_payload(data)
        if session_id is not None:
            self._fight.send_reply("c2gs_flush_buff_ability_drop", session_id, {"errcode": 0, "ability_drop_data": drop_data}, proto_id)
        return

    # Answers the player's pick of an ornament from a card's offer.
    # It places the ornament, gives the gifts that catch up and finishes removing the card.
    # A pick with no matching offer is answered as done with nothing changed.
    def _on_mosaic_ornamens_by_drop(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        index = body.get("index") if body else None
        card = self._curse_ring_ornament_card
        data = self._curse_ring_card_ornaments.get(card) if card is not None else None
        picked_card = None
        if data is None or not isinstance(index, int) or not 1 <= index <= len(data["choose_ornamets"]):
            self._fight.log(f"[fs] c2gs_mosaic_ornamens_by_drop index={index} -- no matching card "
                     f"ornament offer, ack'd as no-op")
        else:
            oid = data["choose_ornamets"][index - 1]["ornamets_id"]
            self._place_ornament(oid, "curse_ring")
            self._gift_pick_catchup(oid)
            del self._curse_ring_card_ornaments[card]
            self._curse_ring_ornament_card = None
            picked_card = card
            if card in self._curse_ring_card_offers:
                self._push_curse_data()
            self._fight.log(f"[fs] card ornament picked: {oid} from card {card}")
        if session_id is not None:
            self._fight.send_reply("c2gs_mosaic_ornamens_by_drop", session_id, {"errcode": 0}, proto_id)
        if picked_card is not None:
            self._curse_ring_finish_removal(picked_card)
        return

    # Answers the player's pick of a phrase from a drop that was offered outside a card.
    # It grants the phrase, ends its offer buff and tells the game.
    # A pick with no matching drop is answered as done with an empty offer.
    def _on_select_buff_ability(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        uuid = body.get("uuid") if body else None
        index = body.get("index") if body else None
        pending = self._curse_ring_pending_drops.get(uuid)
        if pending is None or not (1 <= (index or 0) <= len(pending["ability_drop"])):
            self._fight.log(f"[fs] c2gs_select_buff_ability uuid={uuid} index={index} -- "
                     f"no matching pending offer, ack'd as no-op")
            drop_data = {"ability_drop": [], "ability_refresh_cnt": 0,
                         "discount_refresh": 0, "discount_value": 0.0,
                         "drop_id": 0, "uuid": uuid or 0}
        else:
            chosen = pending["ability_drop"][index - 1]
            self._curse_ring_grant_ability(chosen["id"], chosen["grade"])
            self._cast_phrase_grade_magic(chosen["id"], chosen["grade"])
            del self._curse_ring_pending_drops[uuid]
            if self._curse_ring_offer_buffs.pop(uuid, None) is not None:
                self._push_battle_buffs()
            self._fight.push("gs2c_update_sect_data", {
                "sect_module": self._build_sect_module(),
                })
            self._fight.push("gs2c_update_ability_data", {
                "ability_data": {"ability_id": chosen["id"], "ability_grade": chosen["grade"]},
                "update_reason": tome_fight.PHRASES_ADDED,
                })
            self._refresh_study_cards()
            self._fight.log(f"[fs] c2gs_select_buff_ability uuid={uuid} picked ability "
                     f"{chosen['id']} (grade {chosen['grade']}) -- sect "
                     f"{tome_fight.PHRASES[chosen['id']]['Sect']}")
            drop_data = {"ability_drop": [], "ability_refresh_cnt": 0,
                         "discount_refresh": 0, "discount_value": 0.0,
                         "drop_id": pending["drop_id"], "uuid": uuid}
        if session_id is not None:
            self._fight.send_reply("c2gs_select_buff_ability", session_id, {"errcode": 0, "ability_drop_data": drop_data, "ability_refresh_cnt": 0}, proto_id)
        return

    # The phrase offer for the pool `drop_id`, picked by a hash of `seed_key`.
    # It favours the run's school, and the owned buffs change the count, the upgrade chances and the bonus.
    def _ability_offer_for(self, drop_id: int, seed_key: tuple) -> list:
        _gs = self._fight._gate_session()
        _school = _gs.tome_run.state.school if _gs is not None else None
        return tome_offers.phrase_offer(drop_id, seed_key,
                                    self._curse_ring_owned_abilities,
                                    school=_school, boost=tome_fight.SCHOOL_BOOST,
                                    count_change=sum(int(a[1] or 0) for a in self._owned_buff_args(44) if len(a) > 1),
                                    upgrade_chance=self._astro_slot_chances(),
                                    school_bonus=self._phrase_grant_sect_bonus())

    # Offers the player phrases from the pool `drop_id` as a drop outside a card, with the free refreshes the owned buffs give.
    # It also adds the buff row the pool is shown with.
    # Nothing is offered when the pool has no candidate.
    def _push_buff_ability_drop(self, drop_id: int) -> None:
        offer = self._ability_offer_for(drop_id, (self._fight.current_point_id, drop_id,
                                                  self._curse_ring_next_drop_uuid))
        if not offer:
            self._fight.log(f"[fs] CURSE_RING ability drop_id={drop_id}: no candidates, nothing offered")
            return
        uuid = self._curse_ring_next_drop_uuid
        self._curse_ring_next_drop_uuid += 1
        free_refresh = self._chess_free_refresh(drop_id)
        data = {"ability_drop": offer, "ability_refresh_cnt": 0, "discount_refresh": free_refresh,
                "discount_value": 0.0, "drop_id": drop_id, "uuid": uuid}
        self._curse_ring_pending_drops[uuid] = data
        self._fight.push("gs2c_buff_ability_drop", {"uuid": uuid, "ability_drop_data": self._uuid_drop_payload(data)})
        row_id = self._fight.combat._pool_buff_row(drop_id)
        if row_id is not None:
            self._curse_ring_offer_buffs[uuid] = row_id
            self._push_battle_buffs()
        self._fight.log(f"[fs] CURSE_RING ability drop offered drop_id={drop_id} uuid={uuid} "
                 f"offer={offer}")

    # The drop data in the form the game wants: its refresh count is the paid refreshes less the free ones left.
    @staticmethod
    def _uuid_drop_payload(data: dict) -> dict:
        out = dict(data)
        out["ability_refresh_cnt"] = data["ability_refresh_cnt"] - data.get("discount_refresh", 0)
        return out
