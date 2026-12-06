# The ornaments and buffs of a Tome of Fate run: placing, breaking, using and their effects.

from typing import Optional
import random

from features.tome_of_fate import fight_data as tome_fight
import test_rig
import state_store
from core import seri
from features.tome_of_fate import data as tome_data
from core.router import Request


# The ornament behaviour of a Tome of Fate run.
class TomeOrnaments:
    # How many of the placed ornament slots hold the ornament `oid`.
    def _ornament_owned_count(self, oid: int) -> int:
        return sum(1 for s in self._curse_ring_ornament_slots if s == oid)

    # The chance (0 to 1) for each of the three card slots, from the owned type 45 buffs.
    # It adds up each one's argument, which is in ten-thousandths.
    def _astro_slot_chances(self) -> list:
        rows = self._owned_buff_args(45)
        return [min(1.0, sum(int(r[k] or 0) for r in rows if len(r) > k) / 10000) for k in range(3)]

    # The Lost Value needed for each next debuff: the table's caps, raised by the type 6 buffs and lowered by the type 62 buffs.
    # Each is at least 1.
    def _lv_caps(self) -> list:
        bonus = sum(int(a[0] or 0) for a in self._owned_buff_args(6) if a)
        bonus -= sum(int(a[0] or 0) for a in self._owned_buff_args(62) if a)
        return [max(1, int(c) + bonus) for c in (tome_fight.DEBUFF_GROUPS.get("MaxValue") or [5])]

    # Offers the player ornaments from the pool `pool_id`, none already at its maximum count.
    # They are picked by a hash, so a repeat shows the same offer, and the test rig may force the offer for a card.
    # With a `card_id` the offer is kept on that card; otherwise it is sent as a drop to pick from.
    def _push_buff_ornament_drop(self, pool_id: int, card_id=None) -> None:
        pool = tome_fight.ORNAMENT_POOLS.get(pool_id)
        if not pool:
            self._fight.log(f"[fs] CURSE_RING ornament pool {pool_id} not in data, nothing offered")
            return
        cands = [oid for oid in pool["Ornament"]
                 if oid in tome_fight.ORNAMENTS
                 and self._ornament_owned_count(oid) < tome_fight.ORNAMENTS[oid].get("MaxCount", 1)]
        count = min(int(pool.get("Count") or 1), len(cands))
        offer = []
        forced = test_rig.forced_ornament_offer_for_card(card_id) if card_id is not None else None
        if forced:
            offer = [oid for oid in forced if oid in tome_fight.ORNAMENTS]
            self._fight.log(f"[fs] TEST RIG: card {card_id} ornament offer forced to {offer}")
            cands = []
        for i in range(0 if forced else count):
            h = hash((self._fight.current_point_id, pool_id, self._curse_ring_next_drop_uuid, i))
            pick = cands[h % len(cands)]
            offer.append(pick)
            cands.remove(pick)
        if not offer:
            self._fight.log(f"[fs] CURSE_RING ornament pool {pool_id}: nothing left to offer")
            return
        uuid = self._curse_ring_next_drop_uuid
        self._curse_ring_next_drop_uuid += 1
        choose = [{"index": i + 1, "ornamets_id": oid, "pack_args": ""}
                  for i, oid in enumerate(offer)]
        if card_id is not None:
            self._curse_ring_card_ornaments[card_id] = {
                "choose_ornamets": choose, "is_select": False, "is_finish": False, "uuid": uuid}
            self._curse_ring_ornament_card = card_id
            self._push_curse_data()
            self._fight.log(f"[fs] CURSE_RING card {card_id} holds ornament offer pool={pool_id} uuid={uuid} "
                     f"offer={offer}")
            return
        self._curse_ring_pending_ornament_drops[uuid] = offer
        self._fight.push("gs2c_buff_ornament_drop", {"uuid": uuid, "choose_ornamets": choose})
        self._fight.log(f"[fs] CURSE_RING ornament offer pool={pool_id} uuid={uuid} offer={offer}")

    # Puts the ornament `oid` (from `source`) in the first free slot and returns the slot number.
    # It runs what a placement sets off: phrase grants, uses and the Hallowed Brooch roll.
    # The Dariu Crown, the Scepter's destruction of harmful ornaments and the Hammer of Reinvention run as well.
    # With every slot full it is sent as a scene drop instead, so the player picks the slot to replace, and None is returned.
    def _place_ornament(self, oid, source):
        self._curse_run_stats["ornaments"] = self._curse_run_stats.get("ornaments", 0) + 1
        slot = next((i for i, s in enumerate(self._curse_ring_ornament_slots) if s is None), None)
        if slot is None:
            drop_uuid = self._curse_ring_next_drop_uuid
            self._curse_ring_next_drop_uuid += 1
            self._curse_ring_pending_inlay[drop_uuid] = oid
            self._fight.push("gs2c_battle_drop_list", {
                "drop_list": [{"id": oid, "count": 1, "uuid": drop_uuid,
                "ran_ans_uuid": 0}],
                "breakable_list": []})
            self._fight.log(f"[fs] CURSE_RING ornament {oid} ({source}): all {tome_fight.ORNAMENT_SLOTS} slots full "
                     f"-- pushed as scene drop uuid={drop_uuid}; player picks the slot to replace")
            return None
        pos = slot + 1
        self._curse_ring_ornament_slots[slot] = oid
        self._curse_task_count("ornament_gain")
        self._unlock_illustrated(2, oid)
        grant_row = tome_fight.ORNAMENT_BUFFS.get(int(tome_fight.ORNAMENTS.get(oid, {}).get("MainBuff") or 0)) or {}
        if grant_row.get("Type") == 49 and grant_row.get("Arg"):
            self._grant_phrases_from_pool(int(grant_row["Arg"][0]), f"{source} ornament {oid}")
        self._fight.push("gs2c_update_ornaments_pos_data", {
            "ornaments_data": {"id": pos, "item_id": oid, "entry_list": [],
            "source": source, "is_break": False}})
        self._sync_slot_effects()
        self._fight.log(f"[fs] CURSE_RING ornament {oid} ({tome_fight.ORNAMENTS.get(oid, {}).get('Name')}) "
                 f"placed in slot {pos} via {source}")
        self._run_placement_uses(oid, pos, source)
        if source != "hallowed_brooch":
            self._hallowed_brooch_roll(oid, pos)
        if self._ornament_row(oid).get("Type") == 66:
            self._dariu_crown(pos, oid)
        if oid in tome_fight.SCEPTER_EXTRA_HARMFUL or tome_fight.ORNAMENTS.get(oid, {}).get("GroupId") == 1:
            if any(self._ornament_row(o2).get("Type") == 63
                   for p2, o2 in enumerate(self._curse_ring_ornament_slots, start=1)
                   if o2 is not None and p2 not in self._curse_ring_broken_slots and p2 != pos):
                self._set_ornament_broken(pos, True, f"Darius Scepter destroys negative ornament {oid}")
        if self._ornament_row(oid).get("Type") == 69:
            self._hammer_of_reinvention(oid)
        return pos

    # The attribute arguments of the player's unlocked blessings with buff 15, as (first, second, third).
    # A missing third is 0.
    def _bless_attr_args(self) -> list:
        out = []
        for bless_id in state_store.get_curse_bless_unlocked(self._fight.account_id):
            cfg = tome_data.BLESSINGS.get(bless_id) or {}
            if 15 not in (cfg.get("BuffID") or []):
                continue
            for entry in (cfg.get("BuffArg") or []):
                if isinstance(entry, list) and len(entry) >= 2:
                    out.append((int(entry[0]), int(entry[1]), int(entry[2]) if len(entry) > 2 else 0))
        return out

    # The Law ornament effect now wanted, as (slot, main buff, magic, level), or None when no unbroken type 16 ornament is placed.
    # The level grows by one for each 100 Light Dust held, up to the ornament's limit.
    def _law_want(self) -> Optional[tuple]:
        for pos, oid in enumerate(self._curse_ring_ornament_slots, start=1):
            if oid is None or pos in self._curse_ring_broken_slots:
                continue
            if self._ornament_row(oid).get("Type") != 16:
                continue
            main = int(tome_fight.ORNAMENTS.get(oid, {}).get("MainBuff") or 0)
            args = (tome_fight.ORNAMENT_BUFFS.get(main) or {}).get("Arg") or []
            magic = int(args[1] or 0) if len(args) > 1 else 0
            steps = min(max(self._light_dust(), 0) // 100, int(args[2] or 10) if len(args) > 2 else 10)
            if magic:
                return (pos, main, magic, steps + 1)
        return None

    # Makes the Backup Supplies effect match the Light Dust held.
    # Its magic is cast at a level that grows as the dust falls below the threshold.
    # The earlier cast is aborted when the level changes, and nothing is done when the wanted effect is already applied.
    def _sync_backup_supplies(self) -> None:
        want = None
        for a in self._owned_buff_args(64):
            if a and len(a) > 2 and int(a[2] or 0) and int(a[1] or 0) > 0:
                threshold, step, magic = int(a[0] or 0), int(a[1]), int(a[2])
                steps = max(0, (threshold - self._light_dust()) // step)
                if steps > 0:
                    want = (magic, steps)
                break
        have = self._ld_backup_applied
        if have == want:
            return
        heroes = list(self._fight._hero_uuid_to_buddy_id.keys()) or [self._fight.hero_uuid or 1]
        if have is not None:
            for huid in heroes:
                self._fight.push("gs2c_call_scene", {
                    "method": "abort_magic_by_id", "pack_args": seri.pack(int(huid), have[0])})
        if want is not None:
            for huid in heroes:
                self._fight.push("gs2c_call_scene", {
                    "method": "cast_magic",
                    "pack_args": seri.pack(int(huid), int(huid), want[0], want[1])})
        self._ld_backup_applied = want
        self._fight.log(f"[fs] CURSE_RING Backup Supplies: magic {want[0] if want else None} level "
                 f"{want[1] if want else 0} (was {have})")

    # Sets ornament slot `pos` to `oid` (None empties it), mends it and tells the game.
    def _set_slot(self, pos, oid) -> None:
        self._curse_ring_ornament_slots[pos - 1] = oid
        self._curse_ring_broken_slots.discard(pos)
        data = {"id": pos, "entry_list": [], "source": "curse_ring", "is_break": False}
        if oid is not None:
            data["item_id"] = oid
        self._fight.push("gs2c_update_ornaments_pos_data", {"ornaments_data": data})

    # One ornament of the pool `pool_id` that is not yet at its maximum count, or None if none is left.
    # It is picked by a hash of `seed`, so a repeat gives the same one.
    def _random_pool_ornament(self, pool_id: int, seed):
        pool = tome_fight.ORNAMENT_POOLS.get(pool_id) or {}
        cands = [oid for oid in pool.get("Ornament", [])
                 if oid in tome_fight.ORNAMENTS
                 and self._ornament_owned_count(oid) < tome_fight.ORNAMENTS[oid].get("MaxCount", 1)]
        if not cands:
            return None
        return cands[hash((self._fight.current_point_id, pool_id, seed)) % len(cands)]

    # Applies the Dariu Crown placed in slot `pos`: damages as many other unbroken ornaments as its argument says.
    # They are picked by a hash, and then the crown damages itself.
    def _dariu_crown(self, pos, oid) -> None:
        count = int(self._ornament_row(oid).get("Arg", [0])[0] or 0)
        targets = [p2 for p2, o2 in enumerate(self._curse_ring_ornament_slots, start=1)
                   if o2 is not None and p2 != pos and p2 not in self._curse_ring_broken_slots]
        picked: list = []
        while targets and len(picked) < count:
            pick = targets[hash((self._fight.current_point_id, pos, len(picked), "crown")) % len(targets)]
            picked.append(pick)
            targets.remove(pick)
        for p2 in picked:
            self._set_ornament_broken(p2, True, f"Dariu Crown (slot {pos})")
        self._set_ornament_broken(pos, True, "Dariu Crown itself")
        self._fight.log(f"[fs] CURSE_RING Dariu Crown: damaged slots {picked} and itself (slot {pos})")

    # Applies the Hammer of Reinvention: empties every placed ornament.
    # Each slot is then filled again with an ornament of the pool the hammer names.
    def _hammer_of_reinvention(self, oid) -> None:
        pool_id = int(self._ornament_row(oid).get("Arg", [0])[0] or 0)
        occupied = [p2 for p2, o2 in enumerate(self._curse_ring_ornament_slots, start=1) if o2 is not None]
        for p2 in occupied:
            self._set_slot(p2, None)
        new_ids = []
        for p2 in occupied:
            new = self._random_pool_ornament(pool_id, (p2, "hammer"))
            if new is not None:
                self._set_slot(p2, new)
                new_ids.append((p2, new))
        self._sync_slot_effects()
        self._fight.log(f"[fs] CURSE_RING Hammer of Reinvention (pool {pool_id}): replaced {len(occupied)} "
                 f"slot(s) -> {new_ids}")

    # The buff row of the ornament `oid`'s main buff, or an empty one when it has none.
    def _ornament_row(self, oid: int) -> dict:
        main = int(tome_fight.ORNAMENTS.get(oid, {}).get("MainBuff") or 0)
        return tome_fight.ORNAMENT_BUFFS.get(main) or {}

    # The Tome stacks effect now wanted, as (slot, main buff, magic, stacks).
    # It is None without debuffs or without an unbroken type 21 ornament.
    # Stacks are the debuffs held, apart from the Lost slot one.
    def _tome_want(self) -> Optional[tuple]:
        lost_id = tome_fight.DEBUFF_GROUPS.get("MaxLevelBuffId")
        stacks = min(len([d for d in self._curse_ring_debuffs if d != lost_id]), tome_fight.DEBUFF_LIMIT)
        if stacks <= 0:
            return None
        for pos, oid in enumerate(self._curse_ring_ornament_slots, start=1):
            if oid is None or pos in self._curse_ring_broken_slots:
                continue
            if self._ornament_row(oid).get("Type") != 21:
                continue
            main = int(tome_fight.ORNAMENTS.get(oid, {}).get("MainBuff") or 0)
            magic = int(((tome_fight.ORNAMENT_BUFFS.get(main) or {}).get("Arg") or [0])[0] or 0)
            if magic:
                return (pos, main, magic, stacks)
        return None

    # Brings every ornament's effect up to date: casts the type 52 magics of placed, unbroken ornaments.
    # It aborts those of removed or broken ornaments.
    # Then it refreshes the buffs, the Tome stacks, the stat ornaments and the shop cards, which all depend on what is placed.
    def _sync_slot_effects(self) -> None:
        for pos, oid in enumerate(self._curse_ring_ornament_slots, start=1):
            want = None
            if oid is not None and pos not in self._curse_ring_broken_slots:
                row = self._ornament_row(oid)
                if row.get("Type") == 52 and row.get("Arg"):
                    want = int(row["Arg"][0] or 0) or None
            have = self._curse_ring_magic_on.get(pos)
            if have == want:
                continue
            heroes = list(self._fight._hero_uuid_to_buddy_id.keys()) or [self._fight.hero_uuid or 1]
            if have is not None:
                for huid in heroes:
                    self._fight.push("gs2c_call_scene", {
                        "method": "abort_magic_by_id",
                        "pack_args": seri.pack(int(huid), have)})
                self._fight.log(f"[fs] CURSE_RING slot {pos}: magic {have} removed from {len(heroes)} hero(es)")
            if want is not None:
                for huid in heroes:
                    self._fight.push("gs2c_call_scene", {
                        "method": "cast_magic",
                        "pack_args": seri.pack(int(huid), int(huid), want, 1)})
                self._fight.log(f"[fs] CURSE_RING slot {pos}: magic {want} cast on {len(heroes)} hero(es)")
            if want is None:
                self._curse_ring_magic_on.pop(pos, None)
            else:
                self._curse_ring_magic_on[pos] = want
        self._push_battle_buffs()
        self._sync_tome_stacks()
        self._sync_stat_ornaments()
        self._refresh_shop_cards()

    # The magics (and levels) the stat ornaments now want.
    # Type 51 goes by placed ornaments, 70 by phrases at grade 2 or more, and 71 by rare and epic phrases.
    # Type 73 goes by sects with some but not many phrases, 74 by phrases and 75 by broken slots.
    def _stat_ornament_wants(self) -> dict:
        owned = self._curse_ring_owned_abilities
        want = {}

        # Records that the magic `magic` is wanted at `level`, when both are real.
        def put(magic, level: int) -> None:
            if magic and level > 0:
                want[int(magic)] = int(level)
        for pos, a in self._owned_buff_slots(51):
            put(a[0] if a else 0, min(10, sum(1 for o in self._curse_ring_ornament_slots if o is not None)))
        for pos, a in self._owned_buff_slots(70):
            put(a[0] if a else 0, sum(1 for g in owned.values() if g >= 2))
        for pos, a in self._owned_buff_slots(71):
            if len(a) > 2:
                put(a[0], sum(1 for aid in owned if (tome_fight.PHRASES.get(aid) or {}).get("Quality") == 2))
                put(a[2], sum(1 for aid in owned if (tome_fight.PHRASES.get(aid) or {}).get("Quality") == 3))
        for pos, a in self._owned_buff_slots(73):
            if len(a) > 1:
                per_sect: dict = {}
                for aid in owned:
                    sect = (tome_fight.PHRASES.get(aid) or {}).get("Sect")
                    per_sect[sect] = per_sect.get(sect, 0) + 1
                put(a[1], sum(1 for c in per_sect.values() if 1 < c < int(a[0] or 4)))
        for pos, a in self._owned_buff_slots(74):
            put(a[0] if a else 0, len(owned))
        for pos, a in self._owned_buff_slots(75):
            put(a[0] if a else 0, len(self._curse_ring_broken_slots))
        return want

    # Makes the stat ornament magics match what they want now, aborting and casting on every hero as needed.
    # A Limited Memories ornament is lost when more than 10 phrases are held. A nested call returns at once.
    def _sync_stat_ornaments(self) -> None:
        if getattr(self, "_stat_sync_busy", False):
            return
        self._stat_sync_busy = True
        try:
            for pos, a in self._owned_buff_slots(74):
                if len(self._curse_ring_owned_abilities) > 10:
                    self._fight.log(f"[fs] Limited Memories in slot {pos} lost: {len(self._curse_ring_owned_abilities)} phrases")
                    self._set_slot(pos, None)
                    self._stat_sync_busy = False
                    self._sync_slot_effects()
                    return
            want = self._stat_ornament_wants()
            have = self._stat_magics_applied
            if want == have:
                return
            heroes = list(self._fight._hero_uuid_to_buddy_id.keys()) or [self._fight.hero_uuid or 1]
            for magic in sorted(set(have) | set(want)):
                if have.get(magic) == want.get(magic):
                    continue
                for huid in heroes:
                    if magic in have:
                        self._fight.push("gs2c_call_scene", {
                            "method": "abort_magic_by_id", "pack_args": seri.pack(int(huid), magic)})
                    if magic in want:
                        self._fight.push("gs2c_call_scene", {
                            "method": "cast_magic",
                            "pack_args": seri.pack(int(huid), int(huid), magic, want[magic])})
                self._fight.log(f"[fs] Stat ornament magic {magic}: level {want.get(magic)} (was {have.get(magic)})")
            self._stat_magics_applied = want
        finally:
            self._stat_sync_busy = False

    # Rolls the chance of the first other placed type 42 ornament (the Hallowed Brooch) to place an extra ornament.
    # The extra one comes from the brooch's pool.
    def _hallowed_brooch_roll(self, oid: int, pos: int) -> None:
        for bpos, a in self._owned_buff_slots(42):
            if bpos == pos or len(a) < 2:
                continue
            if random.random() < int(a[0] or 0) / 10000:
                extra = self._random_pool_ornament(int(a[1] or 0), (oid, pos, self._curse_ring_next_drop_uuid))
                if extra is not None:
                    self._fight.log(f"[fs] Hallowed Brooch: extra ornament {extra} from pool {a[1]}")
                    self._place_ornament(extra, "hallowed_brooch")
            break

    # Uses a placed Blue Goblet (type 50) to revive the run's dead heroes at the share of HP its argument gives (of 10000).
    # That spends one of its uses.
    # It returns whether it revived anyone.
    def _blue_goblet_revive(self) -> bool:
        slots = self._owned_buff_slots(50)
        dead = sorted(u for u in self._curse_ring_dead_heroes if u in self._fight._hero_uuid_to_buddy_id)
        if not slots or not dead:
            return False
        pos, args = slots[0]
        ratio = int((args[0] if args else 0) or 10000)
        self._fight.push("gs2c_call_scene", {
            "method": "relive_hero_uuid", "pack_args": seri.pack([int(u) for u in dead], ratio)})
        self._curse_ring_dead_heroes.difference_update(dead)
        self._fight._died_hero_uuids.difference_update(dead)
        self._fight.log(f"[fs] Blue Goblet in slot {pos}: revived {dead} at {ratio}/10000 HP")
        self._spend_ornament_use(pos)
        return True

    # How many uses the ornament in slot `pos` has left, or None if it has unlimited uses.
    # The count starts again when a different ornament takes the slot.
    def _ornament_uses_left(self, pos: int) -> Optional[int]:
        oid = self._curse_ring_ornament_slots[pos - 1]
        total = int((tome_fight.ORNAMENTS.get(oid, {}).get("BuffCount") or -1)) if oid is not None else -1
        if total <= 0:
            return None
        held = self._curse_ring_uses_left.get(pos)
        if held is None or held[0] != oid:
            held = self._curse_ring_uses_left[pos] = [oid, total]
        return held[1]

    # The source tag of the ornament in slot `pos` as the game's buff list names it.
    # A limited-use ornament is named by its slot and id, others by the run.
    def _ornament_buff_source(self, pos: int) -> str:
        if self._ornament_uses_left(pos) is None:
            return "curse_ring"
        return f"ornaments-{pos}-{self._curse_ring_ornament_slots[pos - 1]}"

    # Spends one use of the ornament in slot `pos` and tells the game the count that is left.
    # The ornament breaks when none is left.
    # Unlimited ornaments are left alone.
    def _spend_ornament_use(self, pos: int) -> None:
        left = self._ornament_uses_left(pos)
        if left is None:
            return
        left = max(0, left - 1)
        self._curse_ring_uses_left[pos][1] = left
        oid = self._curse_ring_ornament_slots[pos - 1]
        self._fight.push("gs2c_battle_buff_info", {"buff": {
            "id": int(tome_fight.ORNAMENTS[oid]["MainBuff"]), "uuid": 950000 + pos, "state": 1, "arg": [],
            "level": 1, "layer": 1, "round_count": left, "source": self._ornament_buff_source(pos)}})
        self._fight.log(f"[fs] Ornament {oid} in slot {pos}: use spent, {left} left")
        if left == 0:
            self._set_ornament_broken(pos, True, f"ornament {oid} used up")

    # Breaks or mends the ornament in slot `pos` for `reason`, which is logged, and tells the game.
    # It updates the effects that depend on the ornament.
    # Breaking a type 61 ornament also ends its buff, and one that held Light Dust above the borrow limit lowers it.
    # Mending a repair ornament uses it up.
    def _set_ornament_broken(self, pos: int, broken: bool, reason: str) -> None:
        oid = self._curse_ring_ornament_slots[pos - 1]
        if oid is None or broken == (pos in self._curse_ring_broken_slots):
            return
        if broken:
            self._curse_ring_broken_slots.add(pos)
        else:
            self._curse_ring_broken_slots.discard(pos)
            self._curse_ring_uses_left.pop(pos, None)
        self._fight.push("gs2c_update_ornaments_pos_data", {
            "ornaments_data": {"id": pos, "item_id": oid, "entry_list": [],
            "source": "curse_ring", "is_break": broken}})
        self._sync_slot_effects()
        if broken and self._ornament_row(oid).get("Type") == 61:
            self._fight.push("gs2c_battle_buff_info", {"buff": {
                "id": int(tome_fight.ORNAMENTS[oid]["MainBuff"]), "uuid": 950000 + pos, "state": 0,
                "arg": [], "level": 1, "layer": 1, "round_count": -1, "source": "curse_ring"}})
        if broken and self._light_dust() < -self._ld_borrow_limit():
            self._light_dust_set(self._light_dust())
        state = "damaged" if broken else "repaired"
        self._fight.log(f"[fs] CURSE_RING slot {pos} ({tome_fight.ORNAMENTS.get(oid, {}).get('Name')}) "
                 f"{state} ({reason})")
        if not broken and self._ornament_row(oid).get("Type") in (43, 47) and self._try_consumable_ornament(oid, "repair"):
            self._spend_ornament_use(pos)

    # Rolls for card `card_id` whether each owned type 67 ornament (the Ominous Brooch) damages an ornament.
    # The ornament that breaks is picked by a hash of the card.
    # Other Ominous Brooches are never damaged, and the test rig may override the chance.
    def _roll_ornament_damage(self, card_id: int) -> None:
        override = test_rig.break_chance_override()
        brooch_slots = {p2 for p2, o2 in enumerate(self._curse_ring_ornament_slots, start=1)
                        if o2 is not None and self._ornament_row(o2).get("Type") == 67}
        for idx, args in enumerate(self._owned_buff_args(67)):
            if not args or len(args) < 2:
                continue
            chance = override if override is not None else int(args[1] or 0) / 10000
            roll = (hash((self._fight.current_point_id, card_id, idx, "break")) % 10000) / 10000
            if roll >= chance:
                continue
            targets = [pos for pos, oid in enumerate(self._curse_ring_ornament_slots, start=1)
                       if oid is not None and pos not in self._curse_ring_broken_slots
                       and pos not in brooch_slots]
            if not targets:
                self._fight.log(f"[fs] CURSE_RING Ominous Brooch hit on card {card_id}: no other intact slot")
                return
            pick = targets[hash((self._fight.current_point_id, card_id, idx, "pick")) % len(targets)]
            self._set_ornament_broken(pick, True,
                                      f"Ominous Brooch on card {card_id} (chance {chance:.0%})")

    # Rolls the damage for card `card_id` once only, however often the card is selected.
    def _apply_break_rolls(self, card_id: int) -> None:
        if card_id in self._curse_ring_break_rolled:
            return
        self._curse_ring_break_rolled.add(card_id)
        self._roll_ornament_damage(card_id)

    # Runs what a newly placed ornament does at once: a type 48 ornament mends every broken slot, and a consumable ornament acts.
    # Either one spends a use of its slot.
    def _run_placement_uses(self, oid: int, pos: int, source: str) -> None:
        ran = False
        if self._ornament_row(oid).get("Type") == 48:
            for broken_pos in sorted(self._curse_ring_broken_slots):
                self._set_ornament_broken(broken_pos, False, f"repair by ornament {oid}")
            ran = True
        elif self._try_consumable_ornament(oid, source):
            ran = True
        if ran:
            self._spend_ornament_use(pos)

    # Acts for a consumable ornament.
    # A type 47 one grants the phrases of its pool when the pool needs no choice, and a type 43 one upgrades random phrases.
    # It returns whether it acted.
    def _try_consumable_ornament(self, oid: int, source: str) -> bool:
        main = int(tome_fight.ORNAMENTS.get(oid, {}).get("MainBuff") or 0)
        row = tome_fight.ORNAMENT_BUFFS.get(main) or {}
        t = row.get("Type")
        arg = row.get("Arg") or []
        if t == 47 and arg:
            pool_id = int(arg[0] or 0)
            pool = tome_fight.PHRASE_DROPS.get(pool_id)
            if pool and not pool.get("IsSelect"):
                n = self._grant_phrases_from_pool(pool_id, f"{source} ornament {oid}")
                self._fight.log(f"[fs] CURSE_RING ornament {oid} (instant phrase pool {pool_id}) "
                         f"-> {n} phrase(s)")
                return True
        if t == 43 and arg:
            self._upgrade_random_phrases(arg[0], f"{source} ornament {oid}")
            self._fight.log(f"[fs] CURSE_RING ornament {oid} (ADD_ABILITY_GRADE) ran")
            return True
        return False

    # Pushes the buffs again when the Tome stacks effect that is wanted differs from the one applied.
    def _sync_tome_stacks(self) -> None:
        tome = self._tome_want()
        want = (tome[2], tome[3]) if tome is not None else None
        if want == self._curse_ring_tome_applied:
            return
        self._push_battle_buffs()

    # Answers the player's choice of one of the ornaments offered in a drop.
    # It places the ornament and gives the gifts that catch up with a pick.
    # An offer that is not pending is answered as done with nothing changed.
    def _on_select_buff_ornament(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        uuid = body.get("uuid") if body else None
        index = body.get("index") if body else None
        offer = self._curse_ring_pending_ornament_drops.pop(uuid, None)
        if offer is None or not (1 <= (index or 0) <= len(offer)):
            self._fight.log(f"[fs] c2gs_select_buff_ornament uuid={uuid} index={index} -- "
                     f"no matching pending offer, ack'd as no-op")
        else:
            self._place_ornament(offer[index - 1], "curse_ring")
            self._gift_pick_catchup(offer[index - 1])
        if session_id is not None:
            self._fight.send_reply("c2gs_select_buff_ornament", session_id, {"errcode": 0}, proto_id)
        return

    # Answers the player's choice of a slot for an ornament that found every slot full.
    # It replaces that slot's ornament, and the replaced effect is removed.
    # A drop that is not pending, or a position that is no slot, changes nothing but is answered as done.
    def _on_inlaid_ornaments(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        pos = body.get("pos") if body else None
        uuid = body.get("uuid") if body else None
        oid = self._curse_ring_pending_inlay.get(uuid)
        if oid is None:
            self._fight.log(f"[fs] c2gs_inlaid_ornaments uuid={uuid} -- no pending drop, ack'd as no-op")
        elif not isinstance(pos, int) or not 1 <= pos <= tome_fight.ORNAMENT_SLOTS:
            self._fight.log(f"[fs] c2gs_inlaid_ornaments uuid={uuid} pos={pos} -- not a slot "
                     f"(no replacement chosen); drop kept")
        else:
            del self._curse_ring_pending_inlay[uuid]
            old = self._curse_ring_ornament_slots[pos - 1]
            self._curse_ring_ornament_slots[pos - 1] = oid
            self._curse_task_count("ornament_gain")
            self._unlock_illustrated(2, oid)
            self._curse_ring_broken_slots.discard(pos)
            self._fight.push("gs2c_update_ornaments_pos_data", {
                "ornaments_data": {"id": pos, "item_id": oid, "entry_list": [],
                "source": "curse_ring", "is_break": False}})
            self._sync_slot_effects()
            self._fight.log(f"[fs] c2gs_inlaid_ornaments: ornament {oid} replaces slot {pos} "
                     f"(was {old}); the sync removes the replaced effect")
            self._run_placement_uses(oid, pos, "curse_ring")
        if session_id is not None:
            self._fight.send_reply("c2gs_inlaid_ornaments", session_id, {"errcode": 0}, proto_id)
        return

    # The arguments of every placed, unbroken ornament whose main buff has the type `buff_type`.
    def _owned_buff_args(self, buff_type: int) -> list:
        out = []
        for pos, oid in enumerate(self._curse_ring_ornament_slots, start=1):
            if oid is None or pos in self._curse_ring_broken_slots:
                continue
            main = int(tome_fight.ORNAMENTS.get(oid, {}).get("MainBuff") or 0)
            row = tome_fight.ORNAMENT_BUFFS.get(main) or {}
            if row.get("Type") == buff_type:
                out.append(row.get("Arg") or [])
        return out

    # The (slot, arguments) of every placed, unbroken ornament whose main buff has the type `buff_type`.
    def _owned_buff_slots(self, buff_type: int) -> list:
        out = []
        for pos, oid in enumerate(self._curse_ring_ornament_slots, start=1):
            if oid is None or pos in self._curse_ring_broken_slots:
                continue
            row = self._ornament_row(oid)
            if row.get("Type") == buff_type:
                out.append((pos, row.get("Arg") or []))
        return out

    # Sends the game the full list of battle buffs of the run.
    # It holds the placed ornaments, the offered buffs, the blessings' attributes and the Law and Tome effects.
    # Their old magics are aborted first, since the list replaces what was applied.
    def _push_battle_buffs(self) -> None:
        buffs: list = []
        for pos, oid in enumerate(self._curse_ring_ornament_slots, start=1):
            if oid is None or pos in self._curse_ring_broken_slots:
                continue
            main = int(tome_fight.ORNAMENTS.get(oid, {}).get("MainBuff") or 0)
            if not main or self._ornament_row(oid).get("Type") in (16, 21, 52):
                continue
            _left = self._ornament_uses_left(pos)
            buffs.append({"id": main, "uuid": 950000 + pos, "state": 1, "arg": [],
                          "level": 1, "layer": 1,
                          "round_count": _left if _left is not None else int(tome_fight.ORNAMENTS.get(oid, {}).get("BuffCount", -1)),
                          "source": self._ornament_buff_source(pos)})
        for offer_uuid, row_id in self._curse_ring_offer_buffs.items():
            buffs.append({"id": row_id, "uuid": offer_uuid, "state": 1, "arg": [],
                          "level": 1, "layer": 1, "round_count": -1, "source": "curse_ring"})
        bless_args = self._bless_attr_args()
        if bless_args:
            flat: list = []
            for attr, value, set_type in bless_args:
                for v in (attr, value, set_type):
                    flat.append({"id": len(flat) + 1, "value": v})
            buffs.append({"id": 15, "uuid": 960000, "state": 1, "arg": flat,
                          "level": 1, "layer": 1, "round_count": -1, "source": "bless"})
        tome = self._tome_want()
        law = self._law_want()
        heroes = list(self._fight._hero_uuid_to_buddy_id.keys()) or [self._fight.hero_uuid or 1]
        if self._curse_ring_tome_applied is not None:
            for huid in heroes:
                self._fight.push("gs2c_call_scene", {
                    "method": "abort_magic_by_id",
                    "pack_args": seri.pack(int(huid), self._curse_ring_tome_applied[0])})
        if self._ld_law_applied is not None:
            law_magic = self._ld_law_applied[2]
            for huid in heroes:
                self._fight.push("gs2c_call_scene", {
                    "method": "abort_magic_by_id", "pack_args": seri.pack(int(huid), law_magic)})
        if law is not None:
            pos, main, magic, level = law
            buffs.append({"id": main, "uuid": 950000 + pos, "state": 1, "arg": [],
                          "level": level, "layer": 1, "round_count": -1, "source": "curse_ring"})
        self._ld_law_applied = law
        if tome is not None:
            pos, main, magic, stacks = tome
            buffs.append({"id": main, "uuid": 950000 + pos, "state": 1, "arg": [],
                          "level": stacks, "layer": 1, "round_count": -1, "source": "curse_ring"})
            self._fight.log(f"[fs] CURSE_RING Tome of Eternity: magic {magic} at level {stacks} "
                     f"(was {self._curse_ring_tome_applied})")
            self._curse_ring_tome_applied = (magic, stacks)
        else:
            self._curse_ring_tome_applied = None
        self._fight.push("gs2c_battle_buff_list", {"buff_list": buffs})
