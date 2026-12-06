# Reviving fallen heroes during a fight, paid on the game server and done by the fight server.

from typing import Callable, NamedTuple

import state_store
from core import results
from core.connection import Connection
from core.router import Request, Router
from features.revive import rules


# What reviving needs from the rest of the server.
class ReviveServices(NamedTuple):
    fight: Callable          # () -> this account's fight connection, or None
    stage: Callable          # () -> the stage being played, or None
    last_tower: Callable     # () -> the tower last sent to the game, or None
    push_progress: Callable  # (tower) re-sends the tower's progress
    push_currency: Callable  # (item) sends one currency


# One player's revives.
class Revive:
    # `player` is the connection; `services` reaches the fight and the story screens.
    def __init__(self, player: Connection, services: ReviveServices) -> None:
        self._player = player        # the connection these belong to
        self._services = services    # the fight and the rest of the server

    # Tells `router` which messages are revives.
    def register(self, router: Router) -> None:
        router.add("c2gs_revive_single_hero", self._on_revive)
        router.add("c2gs_revive_heros", self._on_revive)

    # Answers a revive of one hero or of every fallen one.
    def _on_revive(self, request: Request) -> None:
        self._player.reply(request, {"errcode": self._revive(request.name, request.body or {})})

    # Pays for the revive and tells the fight server. Returns the answer code. `name` is the message's name.
    def _revive(self, name: str, body: dict) -> int:
        if not self._player.account_id:
            return results.REFUSED
        fight = self._services.fight()
        if fight is None:
            self._player.log(f"[gate] {name}: no live fight session -- refused")
            return results.REFUSED
        stage = self._services.stage() or getattr(fight, "current_point_id", None)
        prices = rules.price_list(stage)
        if not prices:
            self._player.log(f"[gate] {name}: point {stage} has no RebornId cost row -- refused")
            return results.REFUSED
        heroes = ([int(body.get("uuid") or 0)] if name == "c2gs_revive_single_hero"
                  else fight.curse_events.downed_hero_uuids())
        revived = int(getattr(fight, "_revive_cnt", 0))    # how many revives this fight has had
        item, total = rules.cost(prices, revived, len(heroes))
        if not self._pay(name, item, total):
            return results.REFUSED
        fight.combat.note_heroes_revived(heroes)
        self._push_progress()
        self._player.log(f"[gate] {name} point={stage} heroes={heroes} revive#{revived + 1}.. cost {total} "
                         f"x item {item}")
        return results.OK

    # Takes the price if the player has it. A free revive (no item or no cost) takes nothing.
    def _pay(self, name: str, item: int, total: int) -> bool:
        if not item or not total:
            return True
        if state_store.get_res_amounts(self._player.account_id).get(item, 0) < total:
            self._player.log(f"[gate] {name}: needs {total} of item {item} -- not enough")
            return False
        state_store.add_res_amount(self._player.account_id, item, -total)
        self._services.push_currency(item)
        return True

    # Re-sends the tower's progress, which shows the revive count. An error is only logged.
    def _push_progress(self) -> None:
        tower = self._services.last_tower()
        if tower:
            try:
                self._services.push_progress(tower)
            except Exception as error:
                self._player.log(f"[gate] revive: progress re-push failed: {error}")
