# The inventory on the game server: sending bags and currencies, and giving items of every kind.

from typing import Callable, NamedTuple

import clock
from features.wardrobe import outfits
from features.seer_level import seer
import state_store
from core import awards, item_ids
from core.connection import Connection
from features.inventory import data, rules


# What giving items needs from the rest of the server. Most of these belong to features built after the inventory.
class InventoryServices(NamedTuple):
    weapon_catalog: dict          # weapon item -> its table row, including whose weapon it is
    pictures: set                 # every picture frame picture
    sync_seer: Callable           # sends the Seer level if it changed
    sync_spent: Callable          # (currency) counts Seal of Fate spending for the battle pass
    mail_overflow: Callable       # (items) mails rewards the bags have no room for
    grant_marks: Callable         # (item ids) creates Ancient Marks
    push_weapons: Callable        # sends the weapons
    push_outfits: Callable        # (outfits) sends new outfits
    push_achievements: Callable   # re-sends achievements of the given conditions
    draw_characters: frozenset    # the characters the draws can give; the avatars of the others are free to everyone
    give_character: Callable      # (item) gives it if it is a character: (is new, duplicate rewards), else None
    push_new_characters: Callable # sends the character list, their outfits and the avatars after a new character


# One player's inventory.
class Inventory:
    # `player` is the connection; `services` reaches the systems that items belong to.
    def __init__(self, player: Connection, services: InventoryServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server
        self.clarity_bonus = 0       # Clarity from the daily privilege, shown for this connection only
        self._deleted: set = set()   # the uuids of used-up bag entries the game was already told to forget

    # Adds Clarity shown on top of the saved amount for this connection. Returns the whole bonus.
    def add_clarity_bonus(self, amount: int) -> int:
        self.clarity_bonus += amount
        return self.clarity_bonus

    # Screens. Each logs errors instead of raising.

    # Sends the item bag, first making sure the account has its starting experience books.
    def push_bag(self) -> None:
        try:
            now = int(clock.time())
            account_id = self._player.account_id
            if account_id:
                state_store.ensure_bag_items_seeded(account_id, data.CHARACTER_BOOKS + data.WEAPON_BOOKS,
                                                    data.STARTER_BOOKS)
                self._convert_stored_characters(account_id)
            rows = state_store.get_bag_items(account_id)
            entries = [rules.bag_entry(item, row["uuid"], row["count"], now) for item, row in rows.items()
                       if self._is_held(item, row)]    # accounts seeded earlier still hold some placeholders
            self._player.push("gs2c_bag_items", {"bag_type": data.ITEM_BAG, "item_list": entries})
            self._player.log(f"[gate] pushed gs2c_bag_items bag={data.ITEM_BAG} ({len(entries)} items, all "
                             "real/persistent)")
            self._delete_gone([row["uuid"] for item, row in rows.items() if not self._is_held(item, row)],
                              [row["uuid"] for item, row in rows.items() if self._is_held(item, row)])
        except Exception as error:
            self._player.log(f"[gate] push item_bag failed: {error}")

    # Turns characters that an older server kept in the bag as items into real characters (a duplicate pays its form and
    # marks). The game has no item row for a character and its bag list failed on one, so this also repairs those bags.
    def _convert_stored_characters(self, account_id: str) -> None:
        converted = False
        for item, row in list(state_store.get_bag_items(account_id).items()):
            if row["count"] <= 0 or self._services.give_character(item) is None:
                continue
            for _copy in range(row["count"] - 1):
                self._services.give_character(item)
            state_store.consume_bag_item(account_id, item, row["count"])
            converted = True
            self._player.log(f"[gate] converted {row['count']} character item(s) {item} in the bag into characters")
        if converted:
            self._services.push_weapons()
            self._services.push_new_characters()

    # Whether a bag row is something the player holds: it has a count and is not a placeholder or a picture frame picture.
    # The game has no item for a picture, so the bag list fails on one that an older server left in a bag.
    def _is_held(self, item: int, row: dict) -> bool:
        return row["count"] > 0 and item not in data.PLACEHOLDERS and item not in self._services.pictures

    # Tells the game to forget the bag entries `gone`, once each until they are held again (`held`).
    # The game replaces its bag list on a full push but keeps the entries that list leaves out in its other maps, which
    # the level-up screens read, so a used-up item would still be counted and could be "used" again for nothing.
    def _delete_gone(self, gone: list, held: list) -> None:
        self._deleted.difference_update(held)
        for uuid in [uuid for uuid in gone if uuid not in self._deleted]:
            self._player.push("gs2c_item_delete", {"bag_type": data.ITEM_BAG, "uuid": uuid, "reason": "item_used_up"})
            self._deleted.add(uuid)

    # Sends the new amounts of the listed items.
    def push_changes(self, item_list: list) -> None:
        try:
            if not self._player.account_id or not item_list:
                return
            entries = rules.changed_entries(self._player.account_id, item_list, int(clock.time()))
            used_up = [entry for entry in entries if entry["id"] > item_ids.LAST_CURRENCY_ID and entry["count"] <= 0]
            entries = [entry for entry in entries if entry not in used_up]
            self._delete_gone([entry["uuid"] for entry in used_up], [entry["uuid"] for entry in entries])
            if not entries:
                return
            self._player.push("gs2c_items_update", {"bag_type": data.ITEM_BAG, "item": entries})
            self._player.log(f"[gate] pushed gs2c_items_update for {[entry['id'] for entry in entries]}")
        except Exception as error:
            self._player.log(f"[gate] push items_update failed: {error}")

    # Whether the account may use the avatar `avatar` (it is in the list push_avatars sends).
    def owns_avatar(self, avatar: int) -> bool:
        return avatar in rules.unlocked_avatars(self._player.account_id, self._services.draw_characters)

    # Sends the avatars the account has unlocked. An avatar keeps its entry id whether or not the others are sent.
    def push_avatars(self) -> None:
        try:
            now = int(clock.time())
            entries = [rules.bag_entry(avatar, data.AVATAR_UUID_BASE + data.AVATARS.index(avatar) + 1, 1, now)
                       for avatar in rules.unlocked_avatars(self._player.account_id, self._services.draw_characters)]
            self._player.push("gs2c_bag_items", {"bag_type": data.AVATAR_BAG, "item_list": entries})
            self._player.log(f"[gate] pushed gs2c_bag_items bag={data.AVATAR_BAG} ({len(entries)} avatars)")
        except Exception as error:
            self._player.log(f"[gate] push avatar_bag failed: {error}")

    # Sends every currency amount, then the Seer level if it changed.
    def push_currencies(self) -> None:
        try:
            amounts = rules.currencies(self._player.account_id, self.clarity_bonus)
            self._player.push("gs2c_res_list",
                              {"res_list": [{"id": item, "count": count} for item, count in amounts.items()]})
            self._player.log(f"[gate] pushed gs2c_res_list {amounts}")
        except Exception as error:
            self._player.log(f"[gate] push res_list failed: {error}")
        self._services.sync_seer()

    # Sends one currency's amount. Seer experience sends the level instead; Seal of Fate spending is counted.
    def push_currency(self, item: int) -> None:
        if item == seer.EXP_ITEM:
            self._services.sync_seer()
            return
        if item == data.SEAL_OF_FATE:
            self._services.sync_spent(item)
        try:
            if not self._player.account_id:
                return
            bonus = self.clarity_bonus if item == data.CLARITY_ITEM else 0
            count = rules.currencies(self._player.account_id, bonus).get(item, 0)
            self._player.push("gs2c_res_update", {"id": item, "count": count})
            self._player.log(f"[gate] pushed gs2c_res_update id={item} count={count}")
        except Exception as error:
            self._player.log(f"[gate] push res_update failed: {error}")
        self._services.sync_seer()

    # Giving items

    # Splits rewards into those the bags have room for and those to mail.
    def split_overflow(self, item_list: list) -> tuple[list, list]:
        return rules.split_overflow(self._player.account_id, item_list, self._services.weapon_catalog,
                                    self._services.pictures)

    # Gives (item, count) rewards of every kind and sends what changed. Those the bags cannot hold are mailed.
    # `popup` shows the reward window, naming the screen `source_system_id`. Returns the rewards given now.
    def grant(self, item_list: list, source_system_id: int = awards.NO_SOURCE, popup: bool = True) -> list:
        if not item_list or not self._player.account_id:
            return item_list or []
        item_list, overflow = self.split_overflow(item_list)
        if overflow:
            self._services.mail_overflow(overflow)
        if not item_list:
            return []
        saved = self._save(item_list)
        self._send_changes(item_list, saved)
        try:
            shown = [awards.entry(item, count) for item, count in item_list
                     if count > 0 and item not in self._services.weapon_catalog] + saved["weapons"]
            if shown and popup:
                self._player.push("gs2c_award_record", {"award_list": shown, "source_system_id": source_system_id})
                self._player.log(f"[gate] pushed gs2c_award_record source={source_system_id} "
                                 f"items={[(entry['id'], entry['count']) for entry in shown]}")
        except Exception as error:
            self._player.log(f"[gate] building _grant_items award_record push failed: {error}")
        self._services.sync_seer()
        return item_list

    # Saves each reward where its kind is kept. Returns what kinds changed.
    def _save(self, item_list: list) -> dict:
        account_id = self._player.account_id
        saved = {"currency": False, "bag": False, "weapons": [], "pictures": [], "outfits": [], "marks": [], "characters": False}
        for item, count in item_list:
            if count <= 0:
                continue
            if self._save_characters(item, count, saved):
                continue
            if outfits.is_outfit(item):
                state_store.add_owned_fashion(account_id, item)
                saved["outfits"].append(item)
            elif item in item_ids.PUZZLE_IDS:
                saved["marks"].extend([item] * count)
            elif item in self._services.pictures:
                if state_store.add_extra_chartlet(account_id, item):
                    saved["pictures"].append(item)
            elif item in self._services.weapon_catalog:
                for _copy in range(count):
                    owner = self._services.weapon_catalog[item]["buddy_id"]
                    uuid = state_store.add_instance(account_id, item, owner)
                    saved["weapons"].append(awards.entry(item, 1, uuid))
            elif item <= item_ids.LAST_CURRENCY_ID:
                state_store.add_res_amount(account_id, item, count)
                saved["currency"] = True
            else:
                state_store.add_bag_item(account_id, item, count)
                saved["bag"] = True
        return saved

    # Gives `item` `count` times if it is a character: a new one, or the form and marks of a duplicate.
    # Returns whether it was one, and notes in `saved` what changed.
    def _save_characters(self, item: int, count: int, saved: dict) -> bool:
        for copy in range(count):
            result = self._services.give_character(item)
            if result is None:
                return False
            is_new, duplicate = result
            saved["characters"] = saved["characters"] or is_new
            if duplicate:
                saved["bag"] = saved["currency"] = True
        return True

    # Creates the marks and sends everything that changed, in the order the game expects.
    def _send_changes(self, item_list: list, saved: dict) -> None:
        if saved["marks"]:
            self._services.grant_marks(saved["marks"])
        if saved["currency"]:
            self.push_currencies()
            for item in {item for item, count in item_list if count > 0 and item <= item_ids.LAST_CURRENCY_ID}:
                self.push_currency(item)
        if saved["bag"]:
            self.push_bag()
        if saved["weapons"] or saved["characters"]:
            self._services.push_weapons()
        if saved["characters"]:
            self._services.push_new_characters()
        if saved["outfits"]:
            self._services.push_outfits(saved["outfits"])
        if saved["pictures"]:
            self._services.push_achievements(data.PICTURE_ACHIEVEMENTS)
        for picture in saved["pictures"]:
            try:
                self._player.push("gs2c_chartlet_update", {"chartlet_id": picture})
                self._player.log(f"[gate] pushed gs2c_chartlet_update chartlet_id={picture}")
            except Exception as error:
                self._player.log(f"[gate] push chartlet_update failed: {error}")
