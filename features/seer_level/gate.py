# The Seer level on the game server: role info, level-up notices and journey rewards.

from typing import Callable

import clock
from features.seer_level import seer
import state_store
from core import awards, directory, results
from core.connection import Connection
from core.router import Request, Router
from features.seer_level import rules


# One player's Seer level.
class SeerLevel:
    # `player` is the connection; `grant_items` gives rewards. It is passed in as the inventory is built later.
    def __init__(self, player: Connection, grant_items: Callable) -> None:
        self._player = player              # the connection this belongs to
        self._grant_items = grant_items    # gives journey rewards
        # The (level, experience) the game was last told. Nothing is synced until it has been told once.
        self._sent = None

    # Tells `router` which messages are the Seer level's.
    def register(self, router: Router) -> None:
        router.add("c2gs_journey_gain_reward", self._on_journey_reward)

    # The current Seer level; 1 before anyone is logged in.
    def level(self) -> int:
        return seer.load(self._player.account_id)["lv"] if self._player.account_id else 1

    # The role info, remembering the level and experience it tells the game.
    def role_info(self) -> dict:
        account_id = self._player.account_id
        saved = seer.load(account_id) if account_id else {"lv": 1, "exp": 0}
        self._sent = (saved["lv"], saved["exp"])
        name = directory.display_name(account_id) if account_id else rules.UNNAMED
        return rules.role_info(name, saved["lv"], saved["exp"], int(clock.time()))

    # Screens. Each logs errors instead of raising.

    # Sends the role info.
    def push_role_info(self) -> None:
        try:
            self._player.push("gs2c_role_base_info", {"role_info": self.role_info()})
            self._player.log("[gate] pushed gs2c_role_base_info")
        except Exception as error:
            self._player.log(f"[gate] push role_base_info failed: {error}")

    # Tells the game about a changed level or experience. A level-up also sends what it reaches and opens.
    def sync(self) -> None:
        if not self._player.account_id or self._sent is None:
            return
        saved = seer.load(self._player.account_id)
        current = (saved["lv"], saved["exp"])
        last = self._sent
        if current == last:
            return
        try:
            if current[0] > last[0]:
                self._push_level_up(last[0], current[0])
            self.push_role_info()
        except Exception as error:
            self._player.log(f"[gate] seer sync failed: {error}")

    # Sends the level-up from `old` to `new`, with the journeys reached and the screens opened.
    def _push_level_up(self, old: int, new: int) -> None:
        self._player.push("gs2c_player_upgrade", {"new_level": new})
        for journey in seer.journeys_reached(old, new):
            self.push_journey(journey)
        opened = seer.newly_open_systems(old, new)
        for system in opened:
            self._player.push("gs2c_new_sysopen", {"sys_id": system})
        self._player.log(f"[gate] Seer level {old} -> {new} (opens systems {opened})")

    # Sends every journey and whether its reward can be or has been claimed.
    def push_journeys(self) -> None:
        if not self._player.account_id:
            return
        try:
            rows = seer.journey_levels(self._player.account_id)
            self._player.push("gs2c_journey_list", {"levels": rows})
            claimable = sum(1 for row in rows if row["state"] == seer.JOURNEY_COMPLETE)
            claimed = sum(1 for row in rows if row["state"] == seer.JOURNEY_GAINED)
            self._player.log(f"[gate] pushed gs2c_journey_list ({claimable} claimable, {claimed} claimed)")
        except Exception as error:
            self._player.log(f"[gate] push journey_list failed: {error}")

    # Sends one journey.
    def push_journey(self, journey: int) -> None:
        try:
            row = next(row for row in seer.journey_levels(self._player.account_id) if row["level"] == int(journey))
            self._player.push("gs2c_journey_update", {"level": row})
        except Exception as error:
            self._player.log(f"[gate] push journey_update failed: {error}")

    # Client messages

    # Gives a journey's reward if it can be claimed. The message calls the journey's number "level".
    def _on_journey_reward(self, request: Request) -> None:
        journey = int((request.body or {}).get("level") or 0)
        error, items = (seer.journey_claim(self._player.account_id, journey) if self._player.account_id
                        else (results.REFUSED, []))
        if error == results.OK:
            self.push_journey(journey)
            self._grant_items(items, source_system_id=awards.NO_SOURCE)
        self._player.log(f"[gate] c2gs_journey_gain_reward id={journey} -> err={error} items={items}")
        self._player.reply(request, {"errcode": error})

    # Sends which systems are open. An error is only logged.
    def push_open_systems(self) -> None:
        try:
            locked = set(seer.open_systems(self.level()))    # despite its name, the systems still locked
            opened = rules.open_systems(locked, state_store.get_finished_node_ids(self._player.account_id), seer.SYS_NODES)
            self._player.push("gs2c_sysopen_list", {"sysopen_list": opened})
            self._player.log(f"[gate] pushed gs2c_sysopen_list ({len(opened)} systems)")
        except Exception as error:
            self._player.log(f"[gate] push sysopen_list failed: {error}")

    # Tells the game about the systems that finishing the story node `node` opens, at once instead of at the next login.
    def open_after_node(self, node: int) -> None:
        opened = seer.systems_opened_by_node(node)
        if not opened or not self._player.account_id:
            return
        self.push_open_systems()
        for system in opened:
            self._player.push("gs2c_new_sysopen", {"sys_id": system})
        self._player.log(f"[gate] node {node} opens systems {opened}")
