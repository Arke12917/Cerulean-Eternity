# The roster on the game server: sending the characters and weapons a player owns.

from typing import Callable, NamedTuple, Optional

import clock
import state_store
from core.connection import Connection
from features.roster import data, rules


# What the roster needs from the rest of the server. Most of these belong to features built after the roster.
class RosterServices(NamedTuple):
    support_row: Callable          # (owner, character, row type, index) -> a friend's support character, or None
    fight_team: Callable           # () -> the squad entered for the current fight
    sync_achievements: Callable    # re-sends achievements that changed


# One player's characters and weapons.
class Roster:
    # `player` is the connection; `services` reaches the other systems.
    def __init__(self, player: Connection, services: RosterServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server

    # Cards

    # This player's card for a character, or None for an unknown one.
    def card(self, character: int) -> Optional[dict]:
        return rules.character_card(self._player.account_id, character, self._player.log)

    # Another account's card for a character, as friends and borrowers see it.
    def card_of(self, account_id: str, character: int) -> Optional[dict]:
        return rules.character_card(account_id, character, self._player.log)

    # This player's combat power with a character.
    def combat_power(self, character: int) -> int:
        return rules.combat_power_of(self._player.account_id, character, self._player.log)

    # A squad as the battle screens show it. Without one, the current fight's squad.
    def battle_squad(self, team: Optional[dict] = None) -> list:
        lookups = rules.SquadLookups(support_row=self._services.support_row, log=self._player.log)
        return rules.battle_squad(self._player.account_id,
                                  team if team is not None else self._services.fight_team(), lookups)

    # Screens. Each logs errors instead of raising.

    # Sends every owned character, after any achievements their growth completed.
    def push_characters(self) -> None:
        try:
            cards = [card for card in map(self.card, state_store.list_owned_buddy_ids(self._player.account_id))
                     if card]
            self._services.sync_achievements()
            self._player.push("gs2c_buddy_list", {"buddys": cards})
            self._player.log(f"[gate] pushed gs2c_buddy_list ({len(cards)} owned buddies)")
        except Exception as error:
            self._player.log(f"[gate] push buddy_list failed: {error}")

    # Sends one character.
    def push_character(self, character: int) -> None:
        try:
            card = self.card(character)
            if not card:
                return
            self._player.push("gs2c_buddy_info", {"buddy": card})
            self._player.log(f"[gate] pushed gs2c_buddy_info for buddy_id={character} "
                             f"(favor_lv={card['favor_lv']} favor_exp={card['favor_exp']})")
        except Exception as error:
            self._player.log(f"[gate] push buddy_info failed for buddy_id={character}: {error}")

    # Sends every weapon.
    def push_weapons(self) -> None:
        try:
            cards = [self._weapon_card(uuid, weapon)
                     for uuid, weapon in state_store.list_instances(self._player.account_id).items()]
            self._player.push("gs2c_equip_list", {"equips": cards})
            self._player.log(f"[gate] pushed gs2c_equip_list ({len(cards)} owned instances)")
        except Exception as error:
            self._player.log(f"[gate] push equip_list failed: {error}")

    # Sends one weapon, if it is still held.
    def push_weapon(self, uuid: int) -> None:
        try:
            weapon = state_store.get_instance(self._player.account_id, uuid)
            if weapon is None:
                return
            self._player.push("gs2c_equip_info", {"equip": self._weapon_card(uuid, weapon)})
            self._player.log(f"[gate] pushed gs2c_equip_info for instance={uuid}")
        except Exception as error:
            self._player.log(f"[gate] push equip_info failed for instance={uuid}: {error}")

    # Sends a character after an upgrade: only their card, or with single pushes off the whole list first.
    def push_character_update(self, character: int) -> None:
        if data.SINGLE_PUSH:
            self._services.sync_achievements()
        else:
            self.push_characters()
        self.push_character(character)

    # Sends a weapon after an upgrade: only that weapon, or with single pushes off the whole list.
    def push_weapon_update(self, uuid: int) -> None:
        if data.SINGLE_PUSH:
            self.push_weapon(uuid)
        else:
            self.push_weapons()

    # One weapon's card, dated now if it has no date.
    def _weapon_card(self, uuid: int, weapon: dict) -> dict:
        return rules.weapon_card(self._player.account_id, uuid, weapon, int(clock.time()))
