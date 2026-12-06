# The Light Dust of a Tome of Fate run, which pays for shops, rests and some ornaments.

from features.tome_of_fate import fight_data as tome_fight
import state_store
from features.tome_of_fate import data as tome_data


# The Light Dust behaviour of a Tome of Fate run.
class TomeDust:
    # Credits `amount` Light Dust and sends the drop for it, which the game picks up by itself so the player sees it land.
    def _drop_light_dust(self, amount: int) -> None:
        uuid = self._curse_ring_next_drop_uuid
        self._curse_ring_next_drop_uuid += 1
        self._curse_ring_pending_pickups[uuid] = amount
        self._gain_light_dust(amount)
        self._fight.push("gs2c_battle_drop_list", {
            "drop_list": [{"id": tome_data.LIGHT_DUST_ITEM, "count": amount,
            "uuid": uuid, "ran_ans_uuid": 0}],
            "breakable_list": []})
        self._fight.log(f"[fs] CURSE_RING Light Dust +{amount} uuid={uuid} (credited; drop sent for auto-pickup)")

    # The Light Dust held now, 0 when no gate session is live because the amount is kept on the gate session.
    def _light_dust(self) -> int:
        gs = self._fight._gate_session()
        return getattr(gs.light_dust, "amount", 0) if gs is not None else 0

    # How far below zero Light Dust may go: the sum of the second arguments of the owned type 61 buffs.
    def _ld_borrow_limit(self) -> int:
        return sum(int(a[1] or 0) for a in self._owned_buff_args(61) if a and len(a) > 1)

    # The share (0 to 1) taken off a price paid in items.
    # It is the placed, unbroken ornaments' type 18 buffs (arg / 10000) and type 35 buffs (arg / 100).
    # Each distinct buff counts once, so two ornaments with the same main buff do not stack.
    def _coin_discount(self) -> float:
        seen = set()
        total = 0.0
        for pos, oid in enumerate(self._curse_ring_ornament_slots, start=1):
            if oid is None or pos in self._curse_ring_broken_slots:
                continue
            main = int(tome_fight.ORNAMENTS.get(oid, {}).get("MainBuff") or 0)
            row = tome_fight.ORNAMENT_BUFFS.get(main) or {}
            kind = row.get("Type")
            if kind not in (18, 35) or main in seen:
                continue
            seen.add(main)
            arg = int((row.get("Arg") or [0])[0] or 0)
            total += arg / 10000 if kind == 18 else arg / 100
        return total

    # The share (0 to 1) taken off a price paid in Lost Value: the placed, unbroken ornaments' type 34 buffs (arg / 100).
    # Each distinct buff counts once, so two ornaments with the same main buff do not stack.
    def _curse_discount(self) -> float:
        seen = set()
        total = 0.0
        for pos, oid in enumerate(self._curse_ring_ornament_slots, start=1):
            if oid is None or pos in self._curse_ring_broken_slots:
                continue
            main = int(tome_fight.ORNAMENTS.get(oid, {}).get("MainBuff") or 0)
            row = tome_fight.ORNAMENT_BUFFS.get(main) or {}
            if row.get("Type") != 34 or main in seen:
                continue
            seen.add(main)
            total += int((row.get("Arg") or [0])[0] or 0) / 100
        return total

    # Raises the run's Lost Value by `amount`, settles the debuffs it now earns and tells the game the new value.
    def _add_lost_value(self, amount: int) -> None:
        self._curse_ring_value = self._curse_ring_value + amount
        self._curse_ring_settle_debuffs()
        self._fight.push("gs2c_curse_update_value_and_debuff", {
            "curse_value": self._curse_ring_value,
            "curse_debuff_list": list(self._curse_ring_debuffs), "invalid_debuff_indexs": [],
            })

    # The Light Dust a purchase may use: what is held plus what may be borrowed.
    def _light_dust_spendable(self) -> int:
        return self._light_dust() + self._ld_borrow_limit()

    # The Light Dust a run starts with: what the player's unlocked blessings with buff 14 give of the Light Dust item.
    def _ld_start_bonus(self) -> int:
        total = 0
        for bless_id in state_store.get_curse_bless_unlocked(self._fight.account_id):
            cfg = tome_data.BLESSINGS.get(bless_id) or {}
            if 14 not in (cfg.get("BuffID") or []):
                continue
            for entry in (cfg.get("BuffArg") or []):
                if isinstance(entry, list) and len(entry) >= 2 and int(entry[0]) == tome_data.LIGHT_DUST_ITEM:
                    total += int(entry[1])
        return total

    # Sets the held Light Dust to `value`, no lower than the borrow limit lets it go, and tells the game.
    # With no live gate session nothing is set, because the amount lives there.
    def _light_dust_set(self, value: float) -> None:
        gs = self._fight._gate_session()
        if gs is None:
            self._fight.log("[fs] Light Dust change dropped: no live gate session")
            return
        value = max(-self._ld_borrow_limit(), int(value))
        gs.light_dust.set(value, notify=False)
        self._fight.push("gs2c_virtual_res_update", {
            "id": tome_data.LIGHT_DUST_ITEM, "count": gs.light_dust.amount, "source": 0})
        self._sync_light_dust_effects()

    # Takes `amount` of Light Dust and counts what was really taken towards the "spent item" tasks.
    def _spend_light_dust(self, amount: int) -> None:
        before = self._light_dust()
        self._light_dust_set(before - amount)
        self._curse_task_count(f"spent_item:{tome_data.LIGHT_DUST_ITEM}", before - self._light_dust())

    # Adds `amount` of Light Dust, unless a type 55 buff stops gains.
    # It counts towards the "get item" tasks and the run's stats.
    # A run owning the gain phrase gets the amount times the gain factor.
    def _gain_light_dust(self, amount: int) -> None:
        if amount <= 0 or self._owned_buff_args(55):
            return
        if self._fight._LIGHT_DUST_GAIN_PHRASE in self._curse_ring_owned_abilities:
            amount = amount * self._fight._LIGHT_DUST_GAIN_FACTOR
        self._light_dust_set(self._light_dust() + amount)
        self._curse_task_count(f"get_item:{tome_data.LIGHT_DUST_ITEM}", amount)
        self._curse_run_stats["dust"] = self._curse_run_stats.get("dust", 0) + int(amount)

    # Gives the Light Dust that type 53 buffs grant for selecting a card of `card_type`.
    def _card_select_light_dust(self, card_type: int) -> None:
        for a in self._owned_buff_args(53):
            if a and len(a) > 2 and int(a[2] or 0) == card_type and int(a[1] or 0) > 0:
                self._gain_light_dust(int(a[1]))

    # Grows the held Light Dust by the percent (in ten-thousandths) each type 28 buff states, as a door to a new floor is entered.
    def _floor_light_dust(self) -> None:
        for a in self._owned_buff_args(28):
            if a and int(a[0] or 0) > 0:
                self._light_dust_set(self._light_dust() * (1 + int(a[0]) / 10000))

    # Brings the effects that depend on the held Light Dust up to date: the backup supplies.
    # The buffs are pushed again too when the Law effect wanted changed.
    def _sync_light_dust_effects(self) -> None:
        self._sync_backup_supplies()
        law = self._law_want()
        if law != self._ld_law_applied:
            self._push_battle_buffs()

    # Credits the Light Dust that the game's marker magics stand for, from the magic actions the game reported.
    def _credit_light_dust_markers(self, actions: list) -> None:
        for a in actions or ():
            if a.get("type") != self._fight._MAGIC_ACTION_START:
                continue
            m = a.get("magic") or {}
            amount = self._fight._LIGHT_DUST_MARKER_MAGICS.get(m.get("magic_id"))
            if amount:
                self._fight.log(f"[fs] Light Dust marker {m.get('magic_id')} (uuid={m.get('uuid')} "
                         f"target={m.get('target_uuid')}): +{amount}")
                self._gain_light_dust(amount)
