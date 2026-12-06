# Vulcan's Grace on the game server: gives the picked weapon and sends the event's progress.

from typing import Callable

import state_store
from core import awards
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.vulcans_grace import rules

# One weapon is picked.
ONE = 1


# One player's side of Vulcan's Grace.
class VulcansGrace:
    # `player` is the connection, and `weapon_catalog` holds the data of every weapon.
    # `facts` gives what the event's tasks read about the player (see `rules.task_done`), and `push_weapons` resends the weapons.
    # Both belong to other features.
    def __init__(self, player: Connection, weapon_catalog: dict, facts: Callable[[], dict],
                 push_weapons: Callable[[], None]) -> None:
        self._player = player                    # the connection this belongs to
        self._weapon_catalog = weapon_catalog    # to check the pick and find its wielder
        self._facts = facts                      # what the tasks read: level, draws, finished nodes, scores...
        self._push_weapons = push_weapons        # shows the new weapon

    # Tells `router` which messages are the event's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_activity_gold_equip_gain", self._on_pick)

    # The event's tasks for the game's task list, where its task screen reads them; none before login or without the event.
    def task_entries(self) -> list:
        if not rules.CONFIG or not self._player.account_id:
            return []
        return rules.task_entries(self._facts())

    # Sends the done-task count and claimed picks, at login and after a pick. An error is only logged.
    def push_info(self) -> None:
        if not rules.CONFIG or not self._player.account_id:
            return
        try:
            activity_id = rules.CONFIG["activity_id"]
            done = rules.completed_tasks(self._facts())
            claimed = state_store.get_gold_equip_claimed_indexes(self._player.account_id, activity_id)
            self._player.push("gs2c_activity_gold_equip_info", {"activity_id": activity_id, "complete_task_cnt": done,
                                                                "gained_equip_group_indexs": claimed})
            self._player.log(f"[gate] pushed gs2c_activity_gold_equip_info complete_task_cnt={done}/"
                             f"{rules.CONFIG['task_count_threshold']} claimed_indexes={claimed}")
        except Exception as error:
            self._player.log(f"[gate] push gold_equip_info failed: {error}")

    # Gives the chosen weapon. Refused picks get no answer; failures are only logged.
    def _on_pick(self, request: Request) -> None:
        try:
            activity_id, index = request.body.get("activity_id"), request.body.get("index")
            weapon_id = request.body.get("equip_id")
            if activity_id != rules.CONFIG.get("activity_id"):
                self._refuse(f"unknown activity_id={activity_id}")
                return
            if index != rules.CONFIG["group_index"]:
                self._refuse(f"unknown index={index}")
                return
            claimed = state_store.get_gold_equip_claimed_indexes(self._player.account_id, activity_id)
            reason = rules.refusal(activity_id, index, claimed, self._facts())
            if reason:
                self._refuse(reason)
                return
            if weapon_id not in rules.CONFIG.get("weapon_pool", []):
                self._refuse(f"equip_id={weapon_id} not in pool")
                return
            weapon = self._weapon_catalog.get(weapon_id)
            if not weapon:
                self._refuse(f"equip_id={weapon_id} not in WEAPON_CATALOG")
                return
            self._give(request, activity_id, index, weapon_id, weapon)
        except Exception as error:
            self._player.log(f"[gate] activity_gold_equip_gain failed: {error}")

    # Records the pick, answers, then shows the weapon.
    def _give(self, request: Request, activity_id: int, index: int, weapon_id: int, weapon: dict) -> None:
        weapon_uuid = state_store.add_instance(self._player.account_id, weapon_id, weapon["buddy_id"])
        state_store.mark_gold_equip_claimed(self._player.account_id, activity_id, index)
        self._player.reply(request, {"errcode": OK})
        self._push_weapons()
        self.push_info()
        awards.show(self._player, [awards.entry(weapon_id, ONE, weapon_uuid)])
        self._player.log(f"[gate] {request.name} index={index} granted equip_id={weapon_id} instance={weapon_uuid}")

    # Logs why a pick was refused.
    def _refuse(self, reason: str) -> None:
        self._player.log(f"[gate] activity_gold_equip_gain REFUSED: {reason}")
