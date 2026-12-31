# What the cards of a Tome of Fate floor do: events, shops, rest cards and tasks.

from typing import Optional
import math
import random
import re

from features.tome_of_fate import fight_data as tome_fight, offers as tome_offers
import test_rig
import state_store
from core import seri
from features.tome_of_fate import data as tome_data
from core.router import Request


# The card behaviour of a Tome of Fate run.
class TomeCards:
    # The reward of a task row in the form the game shows: its type, id and amount.
    def _curse_task_reward_dict(self, task_cfg: dict) -> dict:
        award_type = task_cfg.get("AwardTpye")
        return {"reward_type": award_type, "id": task_cfg.get("AwardParam", 0),
                "value": task_cfg.get("AwardCount", 0), "pack_args": ""}

    # The id of the good a shop slot sells, picked by a hash of `seed`, or 0 when nothing fits.
    # It is a phrase from the offer for `drop_id` or an ornament from its pool (and the pools of owned type 58 ornaments).
    # A good already in `used` for this shop is skipped, and an ornament at its maximum count too.
    def _shop_pick_good(self, good_type: int, drop_id: int, seed: tuple, used: set) -> int:
        if good_type == tome_fight.SHOP_SELLS_PHRASE:
            for o in self._ability_offer_for(drop_id, seed):
                if (good_type, o["id"]) not in used:
                    return o["id"]
            return 0
        if good_type == tome_fight.SHOP_SELLS_ORNAMENT:
            pools = [drop_id]
            for _pos, _a in self._owned_buff_slots(58):
                pools += [int(x) for x in _a[:2] if int(x or 0)]
            cand_ids = []
            for pid_ in pools:
                for oid in (tome_fight.ORNAMENT_POOLS.get(pid_) or {}).get("Ornament", []):
                    if oid not in cand_ids:
                        cand_ids.append(oid)
            cands = [oid for oid in cand_ids
                     if oid in tome_fight.ORNAMENTS and (good_type, oid) not in used
                     and self._ornament_owned_count(oid) < tome_fight.ORNAMENTS[oid].get("MaxCount", 1)]
            return cands[hash(seed) % len(cands)] if cands else 0
        return 0

    # Rolls what each slot of the shop `shop_id` sells and at what price type.
    # It is for the card `card_id` on floor `floor_idx` at refresh number `roll`.
    # Slots that need a blessing the player has not unlocked stay shut.
    # The picks are hashes, so a repeat shows the same shop, and the test rig may force the first roll.
    def _roll_shop_slots(self, card_id, shop_id, floor_idx, roll) -> list:
        cfg = tome_fight.SHOPS[shop_id]
        unlocked = state_store.get_curse_bless_unlocked(self._fight.account_id)
        forced = ({int(x["slot"]): x for x in (test_rig.forced_shop_goods_for_card(card_id) or [])}
                  if roll == 0 else {})
        used = set()
        slots = []
        for sid in sorted(cfg["slots"]):
            row = cfg["slots"][sid]
            bless = tome_fight.SHOP_SLOT_BLESSINGS.get(sid, 0)
            slot = {"id": sid, "state": (not bless) or bless in unlocked,
                    "good_type": 0, "good_id": 0, "sell_type": 0, "good_state": False}
            _forced = forced.get(sid)
            if slot["state"] and _forced is not None:
                slot.update(good_type=int(_forced["good_type"]), good_id=int(_forced["good_id"]),
                            sell_type=int(_forced.get("sell_type") or tome_fight.SHOP_COSTS_ITEM), good_state=True)
                used.add((slot["good_type"], slot["good_id"]))
                self._fight.log(f"[fs] TEST RIG: shop card {card_id} slot {sid} forced to {_forced}")
            elif slot["state"]:
                base = (self._fight.current_point_id, floor_idx, card_id, sid, roll)
                sell = tome_offers.weighted_pick(row["CostType"], 1, base + (1,))
                good = tome_offers.weighted_pick(row["GoodDrop"], 2, base + (2,))
                good_id = self._shop_pick_good(good[0], good[1], base + (3,), used) if good else 0
                if sell and good_id:
                    slot.update(good_type=good[0], good_id=good_id, sell_type=sell[0], good_state=True)
                    used.add((good[0], good_id))
            slots.append(slot)
        self._fight.log(f"[fs] Shop: card {card_id} shop {shop_id} roll {roll} -> "
                 f"{[(x['id'], x['good_type'], x['good_id'], x['sell_type']) for x in slots]}")
        return slots

    # The state of a shop card for floor `floor_idx`: its first roll and no refreshes used.
    # It is None when the card's shop is not in the table.
    def _build_shop_state(self, card: dict, floor_idx: int) -> Optional[dict]:
        shop_id = (card.get("arg") or [None])[0]
        if shop_id not in tome_fight.SHOPS:
            self._fight.log(f"[fs] Shop: card {card['id']} names shop {shop_id!r}, not in the shop table")
            return None
        return {"shop_id": shop_id, "floor": floor_idx,
                "slots": self._roll_shop_slots(card["id"], shop_id, floor_idx, 0),
                "refresh_cnt": 0, "free_refresh_cnt": 0, "add_refresh_cnt": 0}

    # The refreshes the owned type 57 buffs add to a shop, as (free ones, paid ones).
    def _shop_refresh_totals(self) -> tuple:
        free = paid = 0
        for a in self._owned_buff_args(57):
            n = int((a[0] if a else 0) or 0)
            if n > 0:
                if len(a) > 1 and int(a[1] or 0) == 1:
                    free += n
                else:
                    paid += n
        return free, paid

    # Refreshes the shop of the card `card_id` (at `card_index`) and returns whether it did.
    # It uses a free refresh first, then the shop's own ones, then the added paid ones.
    # The price in Light Dust has the item discount taken off.
    # Nothing changes when no refresh is left or the player cannot pay.
    def _refresh_shop(self, card_id, card_index) -> bool:
        shop = self._curse_ring_card_shop.get(card_id)
        if not shop:
            self._fight.log(f"[fs] Shop: refresh of card {card_id!r} has no shop, ack as no-op")
            return False
        cfg = tome_fight.SHOPS[shop["shop_id"]]
        free_total, paid_total = self._shop_refresh_totals()
        if free_total - shop["free_refresh_cnt"] > 0:
            counter, price = "free_refresh_cnt", 0
        elif cfg["RefreshCnt"] - shop["refresh_cnt"] > 0:
            counter, price = "refresh_cnt", None
        elif paid_total - shop["add_refresh_cnt"] > 0:
            counter, price = "add_refresh_cnt", None
        else:
            self._fight.log(f"[fs] Shop: card {card_id} has no refresh left, ack as no-op")
            return False
        if price is None:
            price = math.ceil((1 - self._coin_discount()) * int(cfg["RefreshCost"] or 0))
            if price > 0 and int(cfg["RefreshItem"] or 0) == tome_data.LIGHT_DUST_ITEM:
                if self._light_dust_spendable() < price:
                    self._fight.log(f"[fs] Shop: refresh needs {price} Light Dust, has "
                             f"{self._light_dust_spendable()} (with IOU), ack as no-op")
                    return False
                self._spend_light_dust(price)
        shop[counter] += 1
        roll = shop["refresh_cnt"] + shop["free_refresh_cnt"] + shop["add_refresh_cnt"]
        shop["slots"] = self._roll_shop_slots(card_id, shop["shop_id"], shop["floor"], roll)
        self._push_shop_card(card_id, card_index)
        self._fight.log(f"[fs] Shop: card {card_id} refreshed ({counter}), price {price} Light Dust")
        return True

    # The shop of the card `card_id` in the form the game shows, with the phrases not for sale while a type 56 ornament bans them.
    def _build_shop_card_data(self, card_id: int) -> dict:
        shop = self._curse_ring_card_shop.get(card_id)
        if not shop:
            return {"shop_id": 0, "slot_data": [], "refresh_cnt": 0, "free_refresh_cnt": 0, "add_refresh_cnt": 0}
        slots = [dict(x) for x in shop["slots"]]
        if self._shop_bans_phrases():
            for x in slots:
                if x["good_type"] == tome_fight.SHOP_SELLS_PHRASE:
                    x["good_state"] = False
        return {"shop_id": shop["shop_id"], "slot_data": slots,
                "refresh_cnt": shop["refresh_cnt"], "free_refresh_cnt": shop["free_refresh_cnt"],
                "add_refresh_cnt": shop["add_refresh_cnt"]}

    # Sends the game the card `card_id` (at `card_index`) with its shop as it is now.
    def _push_shop_card(self, card_id, card_index) -> None:
        self._fight.push("gs2c_update_card_data", {
            "card_data": {"id": card_id, "index": card_index,
            "new_shop_data": self._build_shop_card_data(card_id)}})

    # Buys the good in slot `slot_id` of the shop on the card `card_id` (at `card_index`) and returns whether it was bought.
    # The price is in an item or in Lost Value, each with its discount, and Light Dust may go below zero up to the borrow limit.
    # A bought phrase starts at grade 1 and an ornament is placed.
    # The Contemplative Hourglass pays a Lost Value price in HP instead.
    # Nothing changes for a good that is gone, banned or too dear.
    def _buy_shop_good(self, card_id, card_index, slot_id) -> bool:
        shop = self._curse_ring_card_shop.get(card_id)
        slot = next((x for x in (shop or {}).get("slots", []) if x["id"] == slot_id), None)
        if slot is None or not slot["state"] or not slot["good_state"] or not slot["good_id"]:
            self._fight.log(f"[fs] Shop: card {card_id} slot {slot_id!r} cannot be bought, ack as no-op")
            return False
        good_id = slot["good_id"]
        if slot["good_type"] == tome_fight.SHOP_SELLS_PHRASE and self._shop_bans_phrases():
            self._fight.log(f"[fs] Shop: phrase {good_id} cannot be bought (Certificate of Default), ack as no-op")
            return False
        cfg = (tome_fight.PHRASES if slot["good_type"] == tome_fight.SHOP_SELLS_PHRASE else tome_fight.ORNAMENTS).get(good_id) or {}
        price = 0
        lost = 0
        if slot["sell_type"] == tome_fight.SHOP_COSTS_LOST_VALUE:
            lost = math.ceil((1 - self._curse_discount()) * int(cfg.get("CurseCostCnt") or 0))
        if slot["sell_type"] == tome_fight.SHOP_COSTS_ITEM:
            price = math.ceil((1 - self._coin_discount()) * int(cfg.get("BuyCostCnt") or 0))
            if price > 0 and int(cfg.get("BuyCostId") or 0) == tome_data.LIGHT_DUST_ITEM:
                if self._light_dust_spendable() < price:
                    self._fight.log(f"[fs] Shop: good {good_id} needs {price} Light Dust, has "
                             f"{self._light_dust_spendable()} (with IOU), ack as no-op")
                    return False
                self._spend_light_dust(price)
        if slot["good_type"] == tome_fight.SHOP_SELLS_PHRASE:
            self._curse_ring_grant_ability(good_id, 1)
            self._fight.push("gs2c_update_sect_data", {"sect_module": self._build_sect_module()})
            self._fight.push("gs2c_update_ability_data", {
                "ability_data": {"ability_id": good_id, "ability_grade": 1},
                "update_reason": tome_fight.PHRASES_ADDED})
            self._cast_phrase_grade_magic(good_id, 1)
            self._refresh_study_cards()
        else:
            self._place_ornament(good_id, "curse_ring")
            self._gift_pick_catchup(good_id)
        if lost:
            hourglass = self._owned_buff_slots(19)
            if hourglass and hourglass[0][1]:
                magic = int(hourglass[0][1][0])
                level = min(100, lost * 10)
                for huid in (list(self._fight._hero_uuid_to_buddy_id.keys()) or [self._fight.hero_uuid or 1]):
                    self._fight.push("gs2c_call_scene", {
                        "method": "cast_magic", "pack_args": seri.pack(int(huid), int(huid), magic, level)})
                self._fight.log(f"[fs] Shop: Contemplative Hourglass pays {lost * 5}% HP instead of {lost} Lost Value")
                lost = 0
            else:
                self._add_lost_value(lost)
        slot["good_state"] = False
        self._push_shop_card(card_id, card_index)
        self._fight.log(f"[fs] Shop: bought good_type={slot['good_type']} good={good_id} slot={slot_id} "
                 f"sell_type={slot['sell_type']} price={price} lost_value=+{lost} -> {self._curse_ring_value}")
        return True

    # The ornament offer an explore rest option holds for the card `card_id`.
    # It is picked once from the option's pool by a hash and then kept, so the offer stays the same.
    # An empty offer is returned when there is nothing to offer.
    def _explore_ornament_drop(self, card_id: int, option_cfg: dict) -> dict:
        empty = {"choose_ornamets": [], "is_select": False, "is_finish": False, "uuid": 0}
        state = self._curse_ring_card_recup.get(card_id)
        if state is None:
            return empty
        pool_id = int((option_cfg.get("Arg") or [0])[0] or 0)
        pool = tome_fight.ORNAMENT_POOLS.get(pool_id)
        held = state.get("explore")
        if held is None and pool:
            cands = [oid for oid in pool["Ornament"]
                     if oid in tome_fight.ORNAMENTS
                     and self._ornament_owned_count(oid) < tome_fight.ORNAMENTS[oid].get("MaxCount", 1)]
            offer = []
            for i in range(min(int(pool.get("Count") or 1), len(cands))):
                pick = cands[hash((self._fight.current_point_id, pool_id, card_id, i)) % len(cands)]
                offer.append(pick)
                cands.remove(pick)
            if offer:
                held = state["explore"] = {"uuid": self._curse_ring_next_drop_uuid, "offer": offer}
                self._curse_ring_next_drop_uuid += 1
                self._fight.log(f"[fs] Explore: card {card_id} offers pool {pool_id} -> {offer}")
        if not held:
            return empty
        return {"choose_ornamets": [{"index": i + 1, "ornamets_id": oid, "pack_args": ""}
                                    for i, oid in enumerate(held["offer"])],
                "is_select": bool(pool and pool.get("IsSelect")), "is_finish": False, "uuid": held["uuid"]}

    # Raises the owned phrase `ability_id` one grade for the price of its next grade, with the item discount.
    # It returns whether it did.
    # Nothing changes for a phrase that is not owned, already at its top grade, with no priced row, or when the player cannot pay.
    def _use_final_preparation(self, ability_id) -> bool:
        grade = self._curse_ring_owned_abilities.get(ability_id)
        if grade is None:
            self._fight.log(f"[fs] Final Preparation: ability {ability_id!r} is not owned, ack as no-op")
            return False
        top = (tome_fight.PHRASES.get(ability_id) or {}).get("MaxGrade", grade)
        if grade >= top:
            self._fight.log(f"[fs] Final Preparation: ability {ability_id} is at max grade {grade}, ack as no-op")
            return False
        row = next((r for r in tome_fight.PHRASE_UPGRADES.get(ability_id, []) if r.get("Grade") == grade + 1), None)
        if row is None or row.get("CostItem") is None:
            self._fight.log(f"[fs] Final Preparation: no priced upgrade row for ability {ability_id} grade "
                     f"{grade + 1}, ack as no-op")
            return False
        price = math.ceil((1 - self._coin_discount()) * int(row.get("CostItemCount") or 0))
        if price > 0 and int(row["CostItem"]) == tome_data.LIGHT_DUST_ITEM:
            if self._light_dust_spendable() < price:
                self._fight.log(f"[fs] Final Preparation: needs {price} Light Dust, has "
                         f"{self._light_dust_spendable()} (with IOU), ack as no-op")
                return False
            self._spend_light_dust(price)
        self._curse_ring_owned_abilities[ability_id] = grade + 1
        self._cast_phrase_grade_magic(ability_id, grade + 1)
        self._fight.push("gs2c_update_ability_data", {
            "ability_data": {"ability_id": ability_id, "ability_grade": grade + 1},
            "update_reason": 2,
            })
        self._refresh_study_cards()
        self._fight.log(f"[fs] Final Preparation: ability {ability_id} grade {grade} -> {grade + 1}, price {price} "
                 f"Light Dust -> {self._light_dust()}")
        return True

    # Gives the hero `hero_uuid` the rest option `option_cfg`: pays its price in Light Dust, with the item discount.
    # Then it revives the hero or casts the option's magic on it.
    # It returns whether it did; a hero that is not on the team, or a price the player cannot pay, changes nothing.
    def _use_recuperation_rest(self, option_cfg, hero_uuid) -> bool:
        if hero_uuid not in self._fight._hero_uuid_to_buddy_id:
            self._fight.log(f"[fs] Rest: hero uuid {hero_uuid!r} is not on the team -- ack'd as no-op")
            return False
        count = int(option_cfg.get("CostCount") or 0)
        price = math.ceil((1 - self._coin_discount()) * count) if count > 0 else 0
        if price > 0 and int(option_cfg.get("CostItem") or 0) == tome_data.LIGHT_DUST_ITEM:
            if self._light_dust_spendable() < price:
                self._fight.log(f"[fs] Rest: needs {price} Light Dust, has {self._light_dust_spendable()} "
                         f"(with IOU) -- ack'd as no-op")
                return False
            self._spend_light_dust(price)
        arg = int((option_cfg.get("Arg") or [0])[0] or 0)
        try:
            if option_cfg.get("Type") == tome_fight.REST_REVIVE_HERO:
                pack_args = seri.pack([int(hero_uuid)], arg)
                method = "relive_hero_uuid"
                self._fight._died_hero_uuids.discard(hero_uuid)
                self._curse_ring_dead_heroes.discard(hero_uuid)
            else:
                pack_args = seri.pack(int(hero_uuid), int(hero_uuid), arg, 1)
                method = "cast_magic"
            self._fight.push("gs2c_call_scene", {"method": method, "pack_args": pack_args})
        except Exception as e:
            self._fight.log(f"[fs] Rest: {option_cfg.get('Name')!r} on hero {hero_uuid} failed: {e}")
            return False
        self._fight.log(f"[fs] Rest: id={option_cfg.get('Id')} Type={option_cfg.get('Type')} hero={hero_uuid} "
                 f"{method} arg={arg} price={price} Light Dust -> {self._light_dust()}")
        return True

    # Sends the shop cards on the board again when the ban on phrases for sale changed, so the game shows the right goods.
    def _refresh_shop_cards(self) -> None:
        ban = self._shop_bans_phrases()
        if ban == getattr(self, "_shop_ban_last", False):
            return
        self._shop_ban_last = ban
        if not self._curse_ring_card_shop or not self._curse_ring_live_cards:
            return
        try:
            for pos, c in enumerate(self._curse_ring_floor_cards(), start=1):
                if c["id"] in self._curse_ring_card_shop and c["id"] in self._curse_ring_live_cards:
                    self._push_shop_card(c["id"], pos)
        except Exception as e:
            self._fight.log(f"[fs] shop card refresh failed: {e}")

    # Whether a placed, unbroken type 56 ornament (the Certificate of Default) stops phrases being bought in shops.
    def _shop_bans_phrases(self) -> bool:
        return bool(self._owned_buff_slots(56))

    # Changes the run's Lost Value the first time the card `card_id` of type `card_type` is opened.
    # The change is what the placed type 60 ornaments for that card type say.
    # The amount and its direction come from the ornament's description text, as no table holds them.
    def _apply_card_entry_lv(self, card_id, card_type) -> None:
        done = getattr(self, "_curse_ring_lv_entry_done", None)
        if done is None:
            done = self._curse_ring_lv_entry_done = set()
        if card_id in done:
            return
        done.add(card_id)
        delta = 0
        for oid in self._curse_ring_ornament_slots:
            if oid is None:
                continue
            main = int(tome_fight.ORNAMENTS.get(oid, {}).get("MainBuff") or 0)
            row = tome_fight.ORNAMENT_BUFFS.get(main) or {}
            if row.get("Type") != 60 or int((row.get("Arg") or [0])[0] or 0) != card_type:
                continue
            desc = tome_fight.ORNAMENTS.get(oid, {}).get("Desc") or ""
            m = re.search(r"(\d+)", desc)
            if not m:
                continue
            amount = int(m.group(1))
            if desc.lower().startswith("reduce"):
                delta -= amount
            elif "increase" in desc.lower():
                delta += amount
        if delta == 0:
            return
        self._curse_ring_value += delta
        if delta < 0:
            self._curse_task_count("lost_value_deleted", -delta)
        self._curse_ring_settle_debuffs()
        self._fight.push("gs2c_curse_update_value_and_debuff", {
            "curse_value": self._curse_ring_value,
            "curse_debuff_list": list(self._curse_ring_debuffs), "invalid_debuff_indexs": []})
        self._fight.log(f"[fs] CURSE_RING card {card_id} (type {card_type}) entry: Lost Value {delta:+d} "
                 f"-> {self._curse_ring_value}")

    # Gives the card `card_id` a phrase offer from the pool `drop_id` and sends the board. The test rig may force the offer.
    # Nothing is offered when the pool has no candidate.
    def _offer_card_ability(self, card_id, drop_id: int) -> None:
        offer = self._ability_offer_for(drop_id, (self._fight.current_point_id, drop_id,
                                                  self._curse_ring_next_drop_uuid))
        _forced = test_rig.forced_ability_offer_for_card(card_id)
        if _forced:
            _ids = [a for a in _forced if a in tome_fight.PHRASES and a not in self._curse_ring_owned_abilities]
            if _ids:
                offer = [{"id": a, "grade": min(tome_fight.PHRASES[a].get("Quality", 1),
                                                tome_fight.PHRASES[a].get("MaxGrade", tome_fight.PHRASES[a].get("Quality", 1)))}
                         for a in _ids]
                self._fight.log(f"[fs] TEST RIG: card {card_id} phrase offer forced to {[o['id'] for o in offer]}")
        if not offer:
            self._fight.log(f"[fs] CURSE_RING card {card_id} ability drop_id={drop_id}: no candidates")
            return
        uuid = self._curse_ring_next_drop_uuid
        self._curse_ring_next_drop_uuid += 1
        free_refresh = self._chess_free_refresh(drop_id)
        data = {"ability_drop": offer, "ability_refresh_cnt": 0, "discount_refresh": free_refresh,
                "discount_value": 0.0, "drop_id": drop_id, "uuid": uuid}
        self._curse_ring_card_offers[card_id] = data
        self._curse_ring_offer_card = card_id
        self._push_curse_data()
        self._fight.log(f"[fs] CURSE_RING card {card_id} holds phrase offer drop_id={drop_id} uuid={uuid} offer={offer}")

    # The tasks a card offers, each with its reward, in the form the game shows.
    def _build_task_card_list(self, card_id: int) -> list:
        ids = self._curse_ring_card_tasks.get(card_id) or []
        out = []
        for tid in ids:
            cfg = tome_fight.TASK_CARDS.get(tid)
            if cfg:
                out.append({"id": tid, "task_reward": self._curse_task_reward_dict(cfg)})
        return out

    # Removes the card at `card_index` from the live board, and its partner card with it, and saves the run.
    # It then opens the door when no card is left.
    # It returns whether it removed one; a card not on the live board changes nothing.
    # `source` names what asked, for the log.
    def _curse_ring_remove_card_at(self, card_index, source) -> bool:
        card_id = self._curse_ring_card_id(card_index)
        _cr_point = tome_data.STAGES.get(self._fight.current_point_id)
        if (_cr_point is not None
                and self._curse_ring_live_cards is not None
                and card_id in self._curse_ring_live_cards):
            _pos = self._curse_ring_live_cards.index(card_id) + 1
            _partner_id, _partner_pos = self._curse_ring_partner_of(
                card_id, self._curse_ring_floor_cards())
            self._curse_ring_live_cards.pop(_pos - 1)
            if _partner_id is not None:
                self._curse_ring_live_cards.remove(_partner_id)
            _remove_body = {"remove_pos": _pos, "boss_index": 0, "round_cnt": 0}
            if not self._curse_ring_live_cards:
                self._curse_ring_open_door()
            if _partner_pos is not None:
                _remove_body["additional_remove_pos"] = _partner_pos
            self._fight.push("gs2c_curse_remove_card", _remove_body)
            self._fight.log(f"[fs] {source} card_index={card_index} "
                     f"removed at pos={_pos} partner={_partner_id} partner_pos={_partner_pos}")
            self._curse_save_snapshot("card_closed")
            return True
        self._fight.log(f"[fs] {source} card_index={card_index} "
                 f"-- not found on live board, ack'd as no-op")
        return False

    # Counts `amount` towards the task goal `key` and checks whether an accepted task is now met.
    # Nothing is counted for an amount below 1.
    def _curse_task_count(self, key: str, amount: int = 1) -> None:
        amount = int(round(amount))
        if amount <= 0:
            return
        self._curse_ring_task_counts[key] = self._curse_ring_task_counts.get(key, 0) + amount
        self._curse_ring_check_task_completions()

    # How far the task `task_id` has come: the count of its goal since it was accepted (`state`'s base), within 0 and its target.
    def _curse_task_progress(self, task_id: int, state: dict) -> int:
        key, target = tome_offers.task_goal(tome_fight.TASK_CARDS[task_id])
        if key is None:
            return 0
        return max(0, min(target, self._curse_ring_task_counts.get(key, 0) - int(state.get("base", 0))))

    # Tells the game the task `task_id` is now in `state` with `done` progress.
    def _curse_task_push(self, task_id, state: int, done: int) -> None:
        cfg = tome_fight.TASK_CARDS.get(task_id)
        if not cfg:
            return
        self._fight.push("gs2c_update_curse_task", {
            "task": {"id": task_id, "state": state, "progress": [{"id": 1, "progress": int(done)}],
            "task_reward": self._curse_task_reward_dict(cfg)},
            })

    # Checks every accepted task still in progress.
    # One that reached its target waits for its reward and counts as a level achievement.
    # One that only moved shows its new progress.
    def _curse_ring_check_task_completions(self) -> None:
        _CURSE_TASK_RECEIVED = 2
        _CURSE_TASK_NOT_GET_AWARD = 3
        for task_id, state in self._curse_ring_accepted_tasks.items():
            if state.get("state") != _CURSE_TASK_RECEIVED:
                continue
            cfg = tome_fight.TASK_CARDS.get(task_id)
            if not cfg:
                continue
            key, target = tome_offers.task_goal(cfg)
            if key is None:
                continue
            done = min(target, self._curse_ring_task_counts.get(key, 0) - int(state.get("base", 0)))
            if done >= target:
                state["state"] = _CURSE_TASK_NOT_GET_AWARD
                state["shown"] = done
                self._tome_achievement("tome_task_lv_%d" % int(cfg.get("Level") or 0), {1158})
                self._curse_task_push(task_id, _CURSE_TASK_NOT_GET_AWARD, done)
                self._fight.log(f"[fs] CURSE_RING task_id={task_id} condition met ({key} {done}/{target}) "
                         f"-> NOT_GET_AWARD")
            elif done != state.get("shown"):
                state["shown"] = done
                self._curse_task_push(task_id, _CURSE_TASK_RECEIVED, done)

    # The rest card `card_id` in the form the game shows: its step and each option with its uses.
    # An explore option also has its ornament offer, and a random upgrade the phrases it could raise.
    def _build_recuperation_card_data(self, card_id) -> dict:
        state = self._curse_ring_card_recup.get(card_id)
        if not state:
            return {"step": 0, "choose_recuperation": 0, "recuperation_data": []}
        recuperation_data = []
        for rid, use_count in state["options"].items():
            _opt = tome_fight.RECUPERATION_OPTIONS.get(rid) or {}
            _cands = (tome_offers.upgradable_phrases(self._curse_ring_owned_abilities)
                      if _opt.get("Type") == tome_fight.REST_UPGRADE_RANDOM else [])
            _drop = {"choose_ornamets": [], "is_select": False, "is_finish": False, "uuid": 0}
            if _opt.get("Type") == tome_fight.REST_GET_ORNAMENTS and use_count:
                _drop = self._explore_ornament_drop(card_id, _opt)
            recuperation_data.append({
                "id": rid, "use_count": use_count,
                "ornaments_drop_data": _drop,
                "random_up_ability_grade": _cands})
        return {"step": state["step"], "choose_recuperation": 0,
                "recuperation_data": recuperation_data}

    # The cards of the floor the run is on, as the stage's table lists them; empty outside a Tome stage.
    def _curse_ring_floor_cards(self) -> list:
        info = tome_data.STAGES.get(self._fight.current_point_id)
        if not info:
            return []
        fi = max(1, min(int(self._curse_ring_floor_idx or 1), len(info["floors"])))
        return info["floor_cards"][fi - 1]

    # The card on the board that goes with `card_id`, and its position, or (None, None).
    # It is a double card's other half, or for a single-slot card the one other live single-slot card of `cards`.
    def _curse_ring_partner_of(self, card_id, cards) -> tuple:
        slot = next((i for i, c in enumerate(cards, start=1) if c["id"] == card_id), None)
        if slot is None or not self._curse_ring_live_cards:
            return None, None
        cfg = cards[slot - 1]
        # Whether a card takes one slot and is not a boss card, which makes it pair with another such card.
        def _single(c: dict) -> bool:
            return len(c.get("pos_list") or []) == 1 and c.get("type") != 4
        if _single(cfg):
            others = [c for c in cards if c["id"] != card_id and _single(c)]
            if len(others) != 1 or others[0]["id"] not in self._curse_ring_live_cards:
                return None, None
            cand = others[0]["id"]
            return cand, self._curse_ring_live_cards.index(cand) + 1
        partner_slot = next((s for s in (cfg.get("pos_list") or []) if s != slot), None)
        if partner_slot is None or not (1 <= partner_slot <= len(cards)):
            return None, None
        cand = cards[partner_slot - 1]["id"]
        if cand not in self._curse_ring_live_cards:
            return None, None
        return cand, self._curse_ring_live_cards.index(cand) + 1

    # Tells the game the door to the next floor is open, which happens when no card is left.
    def _curse_ring_open_door(self) -> None:
        self._fight.push("gs2c_update_curse_door_status", {"door_status": True})
        self._fight.log("[fs] CURSE_RING no cards left -- door opened")

    # The weight of skipping a card, which is always 0.
    def _curse_ring_skip_weight(self) -> int:
        return 0

    # The id of the card at the board position `index` (from 1) on the current floor, or None, logged, when there is none.
    def _curse_ring_card_id(self, index) -> Optional[int]:
        cards = self._curse_ring_floor_cards()
        if isinstance(index, int) and 1 <= index <= len(cards):
            return cards[index - 1]["id"]
        self._fight.log(f"[fs] curse card_index={index} is not on the current floor")
        return None

    # Sends the game the whole board of the current floor: its cards, offers, Lost Value, debuffs, accepted tasks and schools.
    # On the first send of a floor it sets the floor up first: the live cards, events, rest cards, shops and tasks.
    # On floor 1 it also sets the starting Light Dust and buffs.
    # `card_index_override` names the card the player is on when it is not the room's own.
    # A failure to send is logged and swallowed.
    def _push_curse_data(self, card_index_override: Optional[int] = None) -> None:
        point_info = tome_data.STAGES.get(self._fight.current_point_id)
        if not point_info:
            return
        floor_idx = max(1, min(int(getattr(self, "_curse_ring_floor_idx", 1) or 1),
                               len(point_info["floors"])))
        cards = point_info["floor_cards"][floor_idx - 1]
        fresh_floor = getattr(self, "_curse_ring_live_cards_floor", None) != floor_idx
        if fresh_floor:
            self._set_up_curse_floor(cards, floor_idx)
        position_of = {c["id"]: i for i, c in enumerate(cards, start=1)}
        card_index_list = [position_of[cid] for cid in self._curse_ring_live_cards]
        card_list = self._curse_card_entries(cards, position_of)
        try:
            self._attach_card_drops(card_list)
            self._fight.push("gs2c_curse_data",
                             self._curse_data_body(floor_idx, cards, card_index_list, card_list, card_index_override))
            self._fight.log(f"[fs] pushed gs2c_curse_data point_id={self._fight.current_point_id} "
                     f"floor_idx={floor_idx} card_index_list={card_index_list} "
                     f"lost_value={self._curse_ring_value} debuffs={self._curse_ring_debuffs}")
            self._fight.log(f"[fs] gs2c_curse_data full payload: card_list={card_list}")
            if self._fight.account_id:
                try:
                    state_store.set_curse_ring_active_run(
                        self._fight.account_id, self._fight.current_point_id, floor_idx)
                except Exception as e:
                    self._fight.log(f"[fs] set_curse_ring_active_run failed: {e}")
            if fresh_floor:
                self._curse_save_snapshot("floor_start")
        except Exception as e:
            self._fight.log(f"[fs] push curse_data failed: {e}")

    # Sets a floor up the first time it is sent: its live cards, then the events, rest cards, shops and tasks of its cards.
    # On floor 1 the starting Light Dust and buffs are set, and a run not quick-started also resets the Lost Value and run counts.
    # A quick stage whose save holds Light Dust starts with that amount instead of the blessings' start bonus.
    # `cards` are the floor's cards and `floor_idx` its place in the stage.
    def _set_up_curse_floor(self, cards: list, floor_idx) -> None:
        self._curse_ring_live_cards = [c["id"] for c in cards]
        if floor_idx == 1:
            if not self._curse_quick_seeded:
                self._curse_ring_value = 0
                self._curse_run_stats = {"dust": 0, "ornaments": 0}
            self._light_dust_set(self._ld_start_bonus() if self._curse_quick_light_dust is None else self._curse_quick_light_dust)
            self._push_battle_buffs()
        self._curse_ring_live_cards_floor = floor_idx
        self._curse_ring_card_events: dict = {}
        self._draw_floor_events(cards, floor_idx)
        self._prepare_rest_cards(cards)
        self._prepare_shop_cards(cards, floor_idx)
        self._prepare_task_cards(cards, floor_idx)

    # Picks the event of each event card (type 13) from the pool, preferring events not used yet, or the one a test rig forces.
    # The pick is a hash of the stage, floor and card, so the same card always gets the same event. `cards` are the floor's cards.
    def _draw_floor_events(self, cards: list, floor_idx: int) -> None:
        if not tome_fight.EVENT_POOL:
            return
        unused = [e for e in tome_fight.EVENT_POOL if e not in self._curse_ring_used_events]
        draw_pool = unused or tome_fight.EVENT_POOL
        for c in cards:
            if c["type"] == 13:
                card_hash = hash((self._fight.current_point_id, floor_idx, c["id"]))
                forced = test_rig.forced_event_for_card(c["id"])
                self._curse_ring_card_events[c["id"]] = (
                    forced if forced is not None
                    else draw_pool[card_hash % len(draw_pool)])
                if forced is not None:
                    self._fight.log(f"[fs] TEST RIG: card {c['id']} forced to event {forced}")

    # Gives each rest card (type 12) its first step of options from its group. `cards` are the floor's cards.
    def _prepare_rest_cards(self, cards: list) -> None:
        self._curse_ring_card_recup = {}
        for c in cards:
            if c["type"] == 12:
                group_id = (c.get("arg") or [None])[0]
                option_ids = tome_offers.rest_options(group_id, 1)
                self._curse_ring_card_recup[c["id"]] = {
                    "group_id": group_id, "step": 1,
                    "options": {rid: 1 for rid in option_ids},
                }

    # Gives each shop card (type 15) its goods; a card that builds no shop gets none. `cards` are the floor's cards.
    def _prepare_shop_cards(self, cards: list, floor_idx: int) -> None:
        self._curse_ring_card_shop = {}
        for c in cards:
            if c["type"] == 15:
                shop = self._build_shop_state(c, floor_idx)
                if shop is not None:
                    self._curse_ring_card_shop[c["id"]] = shop

    # Gives each task card (type 11) its offer of tasks: the group and how many come from its arguments (3 when not given).
    # `cards` are the floor's cards.
    def _prepare_task_cards(self, cards: list, floor_idx: int) -> None:
        self._curse_ring_card_tasks = {}
        for c in cards:
            if c["type"] == 11:
                arg = c.get("arg") or []
                group_id = arg[0] if arg else None
                offer_count = arg[1] if len(arg) > 1 else 3
                self._curse_ring_card_tasks[c["id"]] = tome_offers.task_offer(
                    group_id, offer_count,
                    (self._fight.current_point_id, floor_idx, c["id"]))

    # Builds the card list the game shows: every card with its place, and the data its kind needs (tasks, rest, event, shop).
    # `position_of` maps a card's id to its place on the floor, counted from 1.
    def _curse_card_entries(self, cards: list, position_of: dict) -> list:
        card_list = []
        for c in cards:
            if c["type"] == 11:
                card_list.append({"id": c["id"], "index": position_of[c["id"]],
                                   "task_list": self._build_task_card_list(c["id"])})
            elif c["type"] == 12:
                card_list.append({"id": c["id"], "index": position_of[c["id"]],
                                   "recuperation_data": self._build_recuperation_card_data(c["id"])})
            elif c["type"] == 13:
                card_list.append({"id": c["id"], "index": position_of[c["id"]], "event_data": {
                    "event_id": self._curse_ring_card_events.get(c["id"], 0),
                    "option_room": []}})
            elif c["type"] == 15:
                card_list.append({"id": c["id"], "index": position_of[c["id"]],
                                   "new_shop_data": self._build_shop_card_data(c["id"])})
            else:
                card_list.append({"id": c["id"], "index": position_of[c["id"]]})
        return card_list

    # Adds to each card entry the ability and ornament offers waiting on that card. `card_list` is changed in place.
    def _attach_card_drops(self, card_list: list) -> None:
        for entry in card_list:
            offer = self._curse_ring_card_offers.get(entry["id"])
            if offer is not None:
                entry["ability_drop_data"] = offer
            ornament_offer = self._curse_ring_card_ornaments.get(entry["id"])
            if ornament_offer is not None:
                entry["ornaments_drop_data"] = ornament_offer

    # Builds the message of the board: the floor, the Lost Value, the cards, the debuffs, the accepted tasks and the schools.
    # `card_index_override` is the card the player is on when it is not the room's own; the room's card is found among `cards`.
    def _curse_data_body(self, floor_idx: int, cards: list, card_index_list: list, card_list: list, card_index_override: Optional[int]) -> dict:
        return {
            "circle_index": floor_idx,
            "curse_value": self._curse_ring_value,
            "card_index_list": card_index_list,
            "ornaments_slot": [],
            "card_list": card_list,
            "curse_debuff_list": list(self._curse_ring_push_debuffs if self._curse_ring_push_debuffs is not None
            else self._curse_ring_debuffs),
            "curse_bless": [],
            "round_cnt": 0,
            "curse_task": [
            {"id": tid, "state": st["state"],
            "progress": [{"id": 1, "progress": self._curse_task_progress(tid, st)}],
            "task_reward": self._curse_task_reward_dict(tome_fight.TASK_CARDS[tid])}
            for tid, st in self._curse_ring_accepted_tasks.items()
            if tid in tome_fight.TASK_CARDS
            ],
            "sect_module": self._build_sect_module(),
            "door_status": False,
            "card_index": (card_index_override if card_index_override is not None else
            next((i for i, c in enumerate(cards, start=1)
            if c["id"] == self._fight.current_room_num), 0)),
            "invalid_debuff_indexs": [],
            "remoduling_count": self._curse_ring_remodel_used,
        }

    # Answers a request to remove a card from the board.
    def _on_request_remove_card(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        card_index = body.get("card_index") if body else None
        self._curse_ring_remove_card_at(card_index, "c2gs_request_remove_card")
        if session_id is not None:
            self._fight.send_reply("c2gs_request_remove_card", session_id, {"errcode": 0}, proto_id)
        return

    # Answers a request to skip a card: it succeeds with the chance of the skip weight, which is 0, so it never does.
    # The answer lists the cards still on the board.
    def _on_curse_skip_card(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        card_id = self._curse_ring_card_id((body or {}).get("index"))
        weight = self._curse_ring_skip_weight()
        success = False
        if (tome_data.STAGES.get(self._fight.current_point_id) is not None
                and self._curse_ring_live_cards is not None
                and card_id in self._curse_ring_live_cards
                and weight > 0):
            success = random.random() * 10000 < weight
        if success:
            self._curse_ring_live_cards.remove(card_id)
        pos_of = {c["id"]: i for i, c in enumerate(self._curse_ring_floor_cards(), start=1)}
        card_index_list = [pos_of[cid] for cid in (self._curse_ring_live_cards or []) if cid in pos_of]
        self._fight.log(f"[fs] c2gs_curse_skip_card index={(body or {}).get('index')} card_id={card_id} "
                 f"weight={weight} success={success}")
        if session_id is not None:
            self._fight.send_reply("c2gs_curse_skip_card", session_id, {
                                "errcode": 0, "card_index_list": card_index_list,
                                "round_cnt": self._curse_ring_fight_round, "success": success}, proto_id)
        return

    # Answers the player's pick of an event option.
    # It applies the option's Lost Value change, its buff effects (a magic, a phrase offer or an ornament) and its Light Dust.
    # Then it closes the event and sends the board.
    # An option that is not found is answered as done with nothing changed.
    def _on_select_event_option(self, request: Request) -> None:
        body = request.body
        card_index = body.get("card_index") if body else None
        option_idx = body.get("option_idx") if body else None
        effect_list: list = []
        card_id = self._curse_ring_card_id(card_index)
        event_id = self._curse_ring_card_events.get(card_id)
        event_cfg = tome_fight.EVENTS.get(event_id) if event_id else None
        option_cfg = None
        if event_id:
            self._add_event_card_lost_value(card_id)
        if event_cfg:
            options = event_cfg.get("Option") or []
            if option_idx and 1 <= option_idx <= len(options):
                option_cfg = tome_fight.EVENT_OPTIONS.get(options[option_idx - 1])
        if option_cfg is None:
            self._fight.log(f"[fs] c2gs_select_event_option card_index={card_index} "
                     f"option_idx={option_idx} event_id={event_id} -- "
                     f"option config not found, ack'd as no-op")
        else:
            self._apply_event_option(option_cfg, effect_list, card_index, option_idx, event_id)
        if card_id in self._curse_ring_card_events:
            if event_id:
                self._curse_ring_used_events.add(event_id)
                self._unlock_illustrated(3, event_id)
            self._curse_ring_card_events[card_id] = 0
            self._push_curse_data(card_index_override=card_index)
        if request.session_id is not None:
            self._fight.send_reply("c2gs_select_event_option", request.session_id, {"errcode": 0, "option_effect_list": effect_list},
                                   request.proto_id)

    # Adds the Lost Value the event card `card_id` carries itself (the "+1" the game shows on it) when its event is answered.
    # The value is in the game's card table, as for a battle card, and it comes before the chosen option's own change.
    # It is added once: the event is marked answered right after, so a second answer finds no event.
    def _add_event_card_lost_value(self, card_id) -> None:
        card = next((c for c in self._curse_ring_floor_cards() if c["id"] == card_id), None)
        amount = int((card or {}).get("curse_value") or 0)
        if amount <= 0:
            return
        self._curse_ring_value += amount
        self._curse_ring_settle_debuffs()
        self._fight.push("gs2c_curse_update_value_and_debuff", {
            "curse_value": self._curse_ring_value,
            "curse_debuff_list": list(self._curse_ring_debuffs), "invalid_debuff_indexs": []})
        self._fight.log(f"[fs] CURSE_RING event card {card_id}: Lost Value +{amount} -> {self._curse_ring_value}")

    # Applies a picked option: its Lost Value change, its buffs and its Light Dust, and logs the result.
    # `effect_list` collects the effects shown to the player; `card_index`, `option_idx` and `event_id` are for the log.
    def _apply_event_option(self, option_cfg, effect_list, card_index, option_idx, event_id) -> None:
        effect_text = option_cfg.get("Effect", "")
        delta = self._apply_option_lost_value(effect_text, effect_list)
        self._apply_option_buffs(option_cfg)
        self._apply_option_light_dust(option_cfg, effect_text)
        self._fight.log(f"[fs] c2gs_select_event_option card_index={card_index} "
                 f"option_idx={option_idx} event_id={event_id} "
                 f"option_id={option_cfg.get('Id')} effect={effect_text!r} "
                 f"lost_value_delta={delta} -- resolved as terminal "
                 f"(no chain), effect_list={effect_list}")

    # Changes the Lost Value by what the option's text says, settles the debuffs and tells the game; answers the change or None.
    # A cut in the value counts toward the tasks. `effect_text` is the option's text and `effect_list` gets the effect shown.
    def _apply_option_lost_value(self, effect_text: str, effect_list: list) -> Optional[int]:
        delta = tome_offers.lost_value_change(effect_text)
        if delta is not None:
            self._curse_ring_value = self._curse_ring_value + delta
            self._curse_ring_settle_debuffs()
            self._curse_ring_settle_debuffs()
            if delta < 0:
                self._curse_task_count("lost_value_deleted", -delta)
            effect_list.append({
                "type": tome_fight.OPTION_CHANGES_LOST_VALUE,
                "value": self._curse_ring_value, "count": 0})
            self._fight.push("gs2c_curse_update_value_and_debuff", {
                          "curse_value": self._curse_ring_value,
                          "curse_debuff_list": list(self._curse_ring_debuffs), "invalid_debuff_indexs": [],
                      })
        return delta

    # Applies the buffs of an option, each by its type: a magic cast on the heroes, an ability offer or an ornament.
    # A type that is not built is logged and skipped.
    def _apply_option_buffs(self, option_cfg: dict) -> None:
        row = tome_fight.OPTION_EFFECTS.get(option_cfg.get("Id")) or {}
        for effect in row.get("MastOptionEffect") or []:
            if effect.get("Id") != 1:
                continue
            buff = tome_fight.OPTION_BUFFS.get(effect.get("Value")) or {}
            buff_type = buff.get("Type")
            if buff_type == 52:
                self._option_cast_magic(effect, buff)
            elif buff_type == 47:
                self._option_ability_drop(effect, buff)
            elif buff_type == 54:
                self._option_ornament(effect, buff)
            else:
                self._fight.log(f"[fs] c2gs_select_event_option buff {effect.get('Value')} "
                         f"type={buff_type} not applied (not built yet)")

    # Casts the buff's magic on every hero, or on the hero when none are known; a failing cast is logged and skipped.
    # `effect` is the option's effect row and `buff` the buff row it names.
    def _option_cast_magic(self, effect, buff) -> None:
        magic_id = (buff.get("Arg") or [0])[0]
        hero_uuids = list(self._fight._hero_uuid_to_buddy_id.keys()) or [self._fight.hero_uuid or 1]
        cast = 0
        for hero_uuid in hero_uuids:
            try:
                pack_args = seri.pack(int(hero_uuid), int(hero_uuid), int(magic_id), 1)
                self._fight.push("gs2c_call_scene", {
                    "method": "cast_magic", "pack_args": pack_args})
                cast += 1
            except Exception as e:
                self._fight.log(f"[fs] c2gs_select_event_option cast_magic(magic={magic_id}, "
                         f"hero={hero_uuid}) failed: {e}")
        self._fight.log(f"[fs] c2gs_select_event_option buff {effect.get('Value')} (ADD_MAGIC_LIST) "
                 f"-> cast magic {magic_id} on {cast} hero(es)")

    # Offers the ability pool the buff names. `effect` is the option's effect row and `buff` the buff row it names.
    def _option_ability_drop(self, effect, buff: dict) -> None:
        pool = (buff.get("Arg") or [0])[0]
        self._push_buff_ability_drop(pool)
        self._fight.log(f"[fs] c2gs_select_event_option buff {effect.get('Value')} "
                 f"(GET_ABILITY) -> ability drop pool {pool} offered")

    # Gives the ornament the buff names, or offers its pool when it names a pool; anything else is logged.
    # `effect` is the option's effect row and `buff` the buff row it names.
    def _option_ornament(self, effect, buff: dict) -> None:
        ornament_arg = int((buff.get("Arg") or [0])[0] or 0)
        if ornament_arg in tome_fight.ORNAMENTS:
            self._place_ornament(ornament_arg, "curse_event")
        elif ornament_arg in tome_fight.ORNAMENT_POOLS:
            self._push_buff_ornament_drop(ornament_arg)
        else:
            self._fight.log(f"[fs] c2gs_select_event_option buff {effect.get('Value')} "
                     f"ornament arg {ornament_arg} is neither an ornament nor a pool")

    # Takes the Light Dust an option costs (a cost option) or gives what its text says it gives.
    # `option_cfg` is the option and `effect_text` its text.
    def _apply_option_light_dust(self, option_cfg: dict, effect_text: str) -> None:
        if option_cfg.get("ConditionType") == 1:
            arg = option_cfg.get("Arg") or []
            if len(arg) >= 2 and int(arg[0] or 0) == tome_data.LIGHT_DUST_ITEM:
                cost = int(arg[1] or 0)
                self._spend_light_dust(cost)
                self._fight.log(f"[fs] c2gs_select_event_option option_id={option_cfg.get('Id')} "
                         f"spent {cost} Light Dust -> {max(0, self._light_dust() - cost)}")
        else:
            gain = sum(int(m.group(1)) for m in re.finditer(
                r"(?:get|receive|gain|obtain) (\d+) Light Dust", effect_text, re.IGNORECASE))
            if gain:
                self._light_dust_set(self._light_dust() + gain)
                self._curse_task_count(f"get_item:{tome_data.LIGHT_DUST_ITEM}", gain)
                self._curse_run_stats["dust"] = self._curse_run_stats.get("dust", 0) + int(gain)
                self._fight.log(f"[fs] c2gs_select_event_option option_id={option_cfg.get('Id')} "
                         f"gained {gain} Light Dust -> {self._light_dust()}")

    # Answers the player using a rest option, which acts by its type.
    # The types lower Lost Value, upgrade a random or a chosen phrase, take an explored ornament, and revive or heal a hero.
    # An option or card that is not found, or a pick outside the offered ones, is answered as done with nothing changed.
    def _on_use_recuperation_func(self, request: Request) -> None:
        body = request.body
        card_index = body.get("card_index") if body else None
        recuperation_id = body.get("recuperation_id") if body else None
        option_cfg = tome_fight.RECUPERATION_OPTIONS.get(recuperation_id)
        card_id = self._curse_ring_card_id(card_index)
        state = self._curse_ring_card_recup.get(card_id)
        if option_cfg is None or state is None or recuperation_id not in state["options"]:
            self._fight.log(f"[fs] c2gs_use_recuperation_func card_index={card_index} "
                     f"recuperation_id={recuperation_id} -- option/card state "
                     f"not found, ack'd as no-op")
        elif option_cfg.get("Type") == tome_fight.REST_LOWER_LOST_VALUE:
            self._rest_lower_lost_value(option_cfg, state, recuperation_id, card_id, card_index)
        elif option_cfg.get("Type") == tome_fight.REST_UPGRADE_RANDOM:
            self._rest_study(body, state, recuperation_id, card_id, card_index)
        elif option_cfg.get("Type") == tome_fight.REST_GET_ORNAMENTS:
            self._rest_explore(body, state, recuperation_id, card_id, card_index)
        elif option_cfg.get("Type") == tome_fight.REST_UPGRADE_CHOSEN:
            arg = body.get("arg") or []
            self._use_final_preparation(arg[0] if arg else None)
        elif option_cfg.get("Type") in (tome_fight.REST_REVIVE_HERO,
                                        tome_fight.REST_HEAL_HERO):
            arg = (body.get("arg") if body else None) or []
            self._use_recuperation_rest(option_cfg, arg[0] if arg else None)
        else:
            self._fight.log(f"[fs] c2gs_use_recuperation_func card_index={card_index} "
                     f"recuperation_id={recuperation_id} Type={option_cfg.get('Type')} "
                     f"({option_cfg.get('Name')!r}) -- not yet implemented "
                     f"(needs Ability/Ornament drop or heal/revive system), "
                     f"ack'd as no-op")
        if request.session_id is not None:
            self._fight.send_reply("c2gs_use_recuperation_func", request.session_id, {"errcode": 0, "reward_ability": [], "reward_item": []},
                                   request.proto_id)

    # Sends the game the rest data of a card again, after one of its options was used.
    # `card_id` is the card and `card_index` its place on the floor.
    def _push_recuperation_update(self, card_id: int, card_index: int) -> None:
        self._fight.push("gs2c_update_recuperation_data", {
            "card_data": {"id": card_id, "index": card_index,
            "recuperation_data": self._build_recuperation_card_data(card_id)},
            })

    # Uses a rest option that lowers the Lost Value by its amount: counts it, settles the debuffs and spends the option.
    # `state` holds the card's options, `recuperation_id` is the option used, `card_id` and `card_index` name the card.
    def _rest_lower_lost_value(self, option_cfg, state, recuperation_id, card_id, card_index) -> None:
        amount = (option_cfg.get("Arg") or [0])[0]
        self._curse_ring_value = self._curse_ring_value - amount
        self._curse_task_count("lost_value_deleted", amount)
        self._curse_ring_settle_debuffs()
        state["options"][recuperation_id] = 0
        self._fight.push("gs2c_curse_update_value_and_debuff", {
                      "curse_value": self._curse_ring_value,
                      "curse_debuff_list": list(self._curse_ring_debuffs), "invalid_debuff_indexs": [],
                  })
        self._push_recuperation_update(card_id, card_index)
        self._fight.log(f"[fs] c2gs_use_recuperation_func card_index={card_index} "
                 f"recuperation_id={recuperation_id} DEC_CURSE_VALUE "
                 f"amount={amount} -> curse_value={self._curse_ring_value}")

    # Uses the Study option: raises the grade of the phrase the player picked from those that can be raised.
    # The option is then spent.
    # A pick outside them is logged and changes nothing. `body` is the request; the other arguments are as in the lowering.
    def _rest_study(self, body: dict, state, recuperation_id, card_id, card_index) -> None:
        arg = body.get("arg") or []
        pick = arg[0] if arg else None
        candidates = tome_offers.upgradable_phrases(self._curse_ring_owned_abilities)
        if not isinstance(pick, int) or not 1 <= pick <= len(candidates):
            self._fight.log(f"[fs] c2gs_use_recuperation_func Study arg={arg} not in "
                     f"candidates {candidates} -- ack'd as no-op")
            return
        ability_id = candidates[pick - 1]
        max_grade = tome_fight.PHRASES[ability_id].get("MaxGrade", self._curse_ring_owned_abilities[ability_id] + 1)
        new_grade = min(self._curse_ring_owned_abilities[ability_id] + 1, max_grade)
        self._curse_ring_owned_abilities[ability_id] = new_grade
        self._cast_phrase_grade_magic(ability_id, new_grade)
        state["options"][recuperation_id] = 0
        self._fight.push("gs2c_update_ability_data", {
            "ability_data": {"ability_id": ability_id, "ability_grade": new_grade},
            "update_reason": 2,
            })
        self._push_recuperation_update(card_id, card_index)
        self._fight.log(f"[fs] c2gs_use_recuperation_func card_index={card_index} "
                 f"recuperation_id={recuperation_id} STUDY ability={ability_id} "
                 f"grade -> {new_grade} (max {max_grade})")

    # Uses the Explore option: gives the ornament the player picked from the offer held for it, and spends the option.
    # A pick with no offer, or an option already used, is logged and changes nothing. The arguments are as in the Study option.
    def _rest_explore(self, body: dict, state, recuperation_id, card_id, card_index) -> None:
        arg = body.get("arg") or []
        pick = arg[0] if arg else None
        held = state.get("explore")
        if (held is None or not state["options"].get(recuperation_id)
                or not isinstance(pick, int) or not 1 <= pick <= len(held["offer"])):
            self._fight.log(f"[fs] c2gs_use_recuperation_func Explore arg={arg}: no matching offer "
                     f"or already used, ack as no-op")
            return
        ornament_id = held["offer"][pick - 1]
        self._place_ornament(ornament_id, "curse_ring")
        self._gift_pick_catchup(ornament_id)
        state["options"][recuperation_id] = 0
        state.pop("explore", None)
        self._push_recuperation_update(card_id, card_index)
        self._fight.log(f"[fs] c2gs_use_recuperation_func card_index={card_index} "
                 f"recuperation_id={recuperation_id} EXPLORE ornament={ornament_id}")

    # Answers a request for the next step of a rest card.
    # Its options become those of the next step in its group, which is the last one at most.
    def _on_curse_recuperation_next_step(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        card_index = body.get("card_index") if body else None
        card_id = self._curse_ring_card_id(card_index)
        state = self._curse_ring_card_recup.get(card_id)
        if state is not None:
            group_steps = tome_fight.RECUPERATION_GROUPS.get(state["group_id"]) or []
            next_step = min(state["step"] + 1, len(group_steps)) if group_steps else state["step"]
            state["step"] = next_step
            state["options"] = {
                rid: 1 for rid in tome_offers.rest_options(state["group_id"], next_step)}
            self._fight.push("gs2c_update_recuperation_data", {
                "card_data": {"id": card_id, "index": card_index,
                "recuperation_data": self._build_recuperation_card_data(card_id)},
                })
            self._fight.log(f"[fs] c2gs_curse_recuperation_next_step card_index={card_index} "
                     f"-> step={next_step}")
        else:
            self._fight.log(f"[fs] c2gs_curse_recuperation_next_step card_index={card_index} "
                     f"-- no live recuperation state, ack'd as no-op")
        if session_id is not None:
            self._fight.send_reply("c2gs_curse_recuperation_next_step", session_id, {"errcode": 0}, proto_id)
        return

    # Answers a request to buy the good in a slot of a shop card.
    def _on_curse_buy_shop_good(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        card_index = body.get("card_index") if body else None
        slot_id = body.get("slot_index") if body else None
        self._buy_shop_good(self._curse_ring_card_id(card_index), card_index, slot_id)
        if session_id is not None:
            self._fight.send_reply("c2gs_curse_buy_shop_good", session_id, {"errcode": 0}, proto_id)
        return

    # Answers a request to refresh the goods of a shop card.
    def _on_curse_refresh_shop_good(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        card_index = body.get("card_index") if body else None
        self._refresh_shop(self._curse_ring_card_id(card_index), card_index)
        if session_id is not None:
            self._fight.send_reply("c2gs_curse_refresh_shop_good", session_id, {"errcode": 0}, proto_id)
        return

    # Answers the player accepting a task card: the task starts counting from now, its card is removed and its progress is sent.
    # A task whose condition is not counted can be accepted but never completes.
    # An unknown task is answered as done with nothing changed.
    def _on_accept_curse_task(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        card_index = body.get("card_index") if body else None
        task_id = body.get("task_id") if body else None
        if task_id in tome_fight.TASK_CARDS:
            _key, _target = tome_offers.task_goal(tome_fight.TASK_CARDS[task_id])
            if _key is None:
                self._fight.log(f"[fs] CURSE_RING task {task_id}: condition "
                         f"{tome_fight.TASK_CARDS[task_id].get('Condition')} is not a counted type, it can "
                         f"be accepted but never completes")
            self._curse_ring_accepted_tasks[task_id] = {
                "state": 2, "base": self._curse_ring_task_counts.get(_key, 0) if _key else 0,
                "shown": 0}
            self._curse_task_push(task_id, 2, 0)
            self._fight.log(f"[fs] c2gs_accept_curse_task card_index={card_index} "
                     f"task_id={task_id} accepted (RECEIVED)")
            self._curse_ring_check_task_completions()
            self._curse_ring_remove_card_at(card_index, "c2gs_accept_curse_task")
        else:
            self._fight.log(f"[fs] c2gs_accept_curse_task card_index={card_index} "
                     f"task_id={task_id} -- unknown task id, ack'd as no-op")
        if session_id is not None:
            self._fight.send_reply("c2gs_accept_curse_task", session_id, {"errcode": 0}, proto_id)
        return

    # Answers the player claiming a met task's reward, which acts by the reward's type.
    # The types are lower Lost Value, Light Dust, a phrase offer, an ornament offer and Echoes of Blessings.
    # A task that is not waiting for its reward is answered as done with nothing changed.
    def _on_get_task_reward(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        task_id = body.get("task_id") if body else None
        state = self._curse_ring_accepted_tasks.get(task_id)
        cfg = tome_fight.TASK_CARDS.get(task_id)
        if state is None or cfg is None or state.get("state") != 3:
            self._fight.log(f"[fs] c2gs_get_task_reward task_id={task_id} -- not "
                     f"NOT_GET_AWARD (state={state}), ack'd as no-op")
        else:
            self._grant_task_reward(task_id, cfg)
            del self._curse_ring_accepted_tasks[task_id]
            self._curse_ring_check_task_completions()
        if session_id is not None:
            self._fight.send_reply("c2gs_get_task_reward", session_id, {"errcode": 0, "is_remove": True}, proto_id)
        return

    # Gives the reward of task card `task_id` by its type; `cfg` is the card's row.
    # A kind that is not built is only logged, and the task still counts as claimed.
    def _grant_task_reward(self, task_id, cfg: dict) -> None:
        award_type = cfg.get("AwardTpye")
        if award_type == tome_fight.REWARD_LOWER_LOST_VALUE:
            self._reward_lower_lost_value(task_id, cfg)
        elif (award_type == tome_fight.REWARD_AWARD
                and cfg.get("AwardCount", 0) > 0
                and cfg.get("AwardParam") == tome_data.LIGHT_DUST_ITEM):
            self._light_dust_set(self._light_dust() + int(cfg["AwardCount"]))
            self._curse_run_stats["dust"] = self._curse_run_stats.get("dust", 0) + int(cfg["AwardCount"])
            self._fight.log(f"[fs] c2gs_get_task_reward task_id={task_id} Light Dust +{cfg['AwardCount']} "
                     f"-> {self._light_dust()}")
        elif award_type == tome_fight.REWARD_BUFF:
            self._reward_buff(task_id, cfg)
        elif award_type == tome_fight.REWARD_ORNAMENT_POOL:
            self._push_buff_ornament_drop(int(cfg.get("AwardParam") or 0))
            self._fight.log(f"[fs] c2gs_get_task_reward task_id={task_id} ornament offer from pool "
                     f"{cfg.get('AwardParam')}")
        elif (award_type == tome_fight.REWARD_AWARD
                and cfg.get("AwardCount", 0) == 0):
            self._reward_echo_of_blessings(task_id, cfg)
        else:
            self._fight.log(f"[fs] c2gs_get_task_reward task_id={task_id} "
                     f"AwardTpye={award_type} AwardParam={cfg.get('AwardParam')} "
                     f"AwardCount={cfg.get('AwardCount')} -- not yet grantable "
                     f"(needs Ability/Ornament/Light-Dust system), claimed "
                     f"without a real grant")

    # Lowers the Lost Value by the reward's amount, counts it for the tasks, settles the debuffs and shows the new value.
    def _reward_lower_lost_value(self, task_id: int, cfg) -> None:
        amount = cfg.get("AwardParam", 0)
        self._curse_ring_value = self._curse_ring_value - amount
        self._curse_ring_settle_debuffs()
        self._curse_task_count("lost_value_deleted", amount)
        self._fight.push("gs2c_curse_update_value_and_debuff", {
                      "curse_value": self._curse_ring_value,
                      "curse_debuff_list": list(self._curse_ring_debuffs), "invalid_debuff_indexs": [],
                  })
        self._fight.log(f"[fs] c2gs_get_task_reward task_id={task_id} "
                 f"DEC_CURSE amount={amount} -> curse_value={self._curse_ring_value}")

    # Gives a battle buff reward: a buff that drops a phrase offers the phrase pool, and any other is claimed without a grant.
    def _reward_buff(self, task_id: int, cfg: dict) -> None:
        buff_row = tome_fight.TASK_BUFFS.get(cfg.get("AwardParam"))
        if buff_row and buff_row["type"] == tome_fight.TASK_BUFF_DROPS_PHRASE:
            self._push_buff_ability_drop(int(buff_row["arg"][0]))
            self._fight.log(f"[fs] c2gs_get_task_reward task_id={task_id} phrase offer from pool "
                     f"{buff_row['arg'][0]} (buff {cfg.get('AwardParam')})")
        else:
            self._fight.log(f"[fs] c2gs_get_task_reward task_id={task_id} BUFF {cfg.get('AwardParam')} "
                     f"is not a phrase-drop buff, claimed without a grant")

    # Gives Echoes of Blessings through the gate, as many as the reward's amount; a failing grant is logged.
    def _reward_echo_of_blessings(self, task_id: int, cfg) -> None:
        amount = cfg.get("AwardParam", 0)
        gate_session = self._fight._gate_session()
        if gate_session is not None:
            try:
                gate_session.tome_run.grant_task_reward(
                    tome_fight.ECHO_OF_BLESSINGS_ITEM, amount)
            except Exception as e:
                self._fight.log(f"[fs] c2gs_get_task_reward item grant failed: {e}")
        self._fight.log(f"[fs] c2gs_get_task_reward task_id={task_id} "
                 f"GET_AWARD Echo of Blessings x{amount}")

    # Answers the player entering the door to the next floor: it advances the floor and grows the Light Dust.
    # It also counts the floor for the week and the ring's records.
    # On the final floor nothing advances, and the game shows the settle screen itself.
    def _on_curse_enter_door(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        point_info = tome_data.STAGES.get(self._fight.current_point_id)
        if point_info and self._curse_ring_floor_idx < len(point_info["floors"]):
            self._curse_ring_floor_idx += 1
            self._fight.log(f"[fs] c2gs_curse_enter_door point_id={self._fight.current_point_id} "
                     f"-> floor_idx advanced to {self._curse_ring_floor_idx} "
                     f"(client resolves the transition itself)")
            self._floor_light_dust()
            _gs = self._fight._gate_session()
            if _gs is not None:
                try:
                    _gs.tome_course.count_week("floor_clear")
                except Exception as e:
                    self._fight.log(f"[fs] CURSE_RING week progress push failed: {e}")
                try:
                    _gs.tome_run.advance_floor(self._fight.current_point_id, self._curse_ring_floor_idx)
                    _gs.tome_rings.record_floors_passed(self._fight.current_point_id, self._curse_ring_floor_idx - 1)
                except Exception as e:
                    self._fight.log(f"[fs] CURSE_RING floor progress push failed: {e}")
        else:
            self._fight.log(f"[fs] c2gs_curse_enter_door point_id={self._fight.current_point_id} "
                     f"-> already on final floor or no point_info; client will "
                     f"treat this as is_end_ring() and show the settle screen")
        if session_id is not None:
            self._fight.send_reply("c2gs_curse_enter_door", session_id, {"errcode": 0}, proto_id)
        return
