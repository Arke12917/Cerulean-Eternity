# The new player privilege on the game server: the daily Clarity the game can claim.

from typing import Callable, NamedTuple

import clock
from core import awards, daily_reset, results
from core.connection import Connection
from core.router import Request, Router
from features.event_menu import data as event_menu_data
from features.inventory import data as inventory_data
from features.clarity_privilege import rules
from features.progression import data as progression_data


# What claiming Clarity needs from the rest of the server.
class PrivilegeServices(NamedTuple):
    add_clarity: Callable      # (amount) -> the connection's Clarity bonus after adding it
    push_currencies: Callable  # sends every currency
    load_claims: Callable      # () -> the saved claims: privilege id as text -> when it was last claimed
    save_claims: Callable      # (claims) saves them, so that a new login still knows what was claimed today


# One player's new player privilege.
class ClarityPrivilege:
    # `player` is the connection; `services` reaches the currencies.
    def __init__(self, player: Connection, services: PrivilegeServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the currencies and the saved claims

    # Tells `router` which messages are the privilege's.
    def register(self, router: Router) -> None:
        router.add("c2gs_get_privilege_reward", self._on_claim)

    # Sends the privilege as open, with its last claims. An error is only logged.
    def push_status(self) -> None:
        try:
            ends = int(clock.time()) + event_menu_data.OPEN_DAYS * daily_reset.DAY_SECONDS
            claims = [{"id": int(privilege), "last_reward_time": when} for privilege, when in self._services.load_claims().items()]
            self._player.push("gs2c_new_bie_privilege_update",
                              {"is_open": True, "get_reward_list": claims, "end_time": ends})
            self._player.log(f"[gate] pushed gs2c_new_bie_privilege_update (is_open=True, "
                             f"{len(claims)} claim record(s))")
        except Exception as error:
            self._player.log(f"[gate] push new_bie_privilege_update failed: {error}")

    # Gives the privilege's Clarity, once per game day.
    # Other privileges, and a second claim the same day, are refused and not answered: the game's button is not offered then.
    # The claim time is saved with the account, so logging in again does not allow another claim the same day.
    # The Clarity it gives is only shown for the connection, as the inventory keeps it.
    def _on_claim(self, request: Request) -> None:
        try:
            privilege = request.body.get("privilege_id")
            row = progression_data.PRIVILEGES.get("clarity", {})
            if privilege != row.get("privilege_id"):
                self._player.log(f"[gate] get_privilege_reward REFUSED: unrecognized privilege_id={privilege}")
                return
            claims = self._services.load_claims()
            if not rules.can_claim(claims.get(str(privilege)), int(clock.time())):
                self._player.log(f"[gate] get_privilege_reward REFUSED: privilege_id={privilege} already claimed today")
                return
            amount = row.get("amount", 0)
            bonus = self._services.add_clarity(amount)
            claims[str(privilege)] = int(clock.time())
            self._services.save_claims(claims)
            self._services.push_currencies()
            self.push_status()
            self._player.reply(request, {"errcode": results.OK})
            awards.show(self._player, [awards.entry(row.get("item_id", inventory_data.CLARITY_ITEM), amount)])
            self._player.log(f"[gate] c2gs_get_privilege_reward privilege_id={privilege} "
                             f"+{amount} Clarity (shown for this connection, total bonus={bonus})")
        except Exception as error:
            self._player.log(f"[gate] get_privilege_reward failed: {error}")
