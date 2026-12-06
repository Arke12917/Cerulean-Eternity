# Support characters on the game server: sending the support screen, picking a character and paying its owner.

from typing import Callable, NamedTuple

import clock
import test_rig
from core import directory
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.assist import data, rules

# The "refused" answer to a pick. Only 0 is in the game's error table, so the game shows no message.
REFUSED = 1
# The screen's counters a developer may replace to test the game's display.
PROBED_COUNTERS = ("stranger_help_cnt", "today_assist_cnt")


# What support characters need from the rest of the server.
class AssistServices(NamedTuple):
    lookups: rules.RowLookups    # how a support row is built
    grant_items: Callable        # gives items, for points that fell due


# One player's support characters.
class SupportCharacters:
    # `player` is the connection; `services` reaches the character and item code that stays outside.
    def __init__(self, player: Connection, services: AssistServices) -> None:
        self._player = player          # the connection this belongs to
        self._services = services      # the rest of the server
        self._seed = 0                 # changes the order of the offered characters; each refresh raises it
        self._refresh_time = 0         # when the player last refreshed the list, 0 if not on this connection

    # Tells `router` which messages are about support characters, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_set_fight_assist_buddy", self._on_pick)
        router.add("c2gs_refresh_push_list", self._on_refresh)
        router.add("c2gs_refresh_all_push_list", self._on_refresh)

    # A support row for a team member picked from `owner`'s characters.
    def row(self, owner: str, character: int, row_type: int, index: int) -> dict:
        return rules.support_row(self._services.lookups, owner, character, row_type, index)

    # Pays points that fell due, then sends the support screen. An error is only logged.
    def push_pool(self) -> None:
        account_id = self._player.account_id
        if not account_id:
            return
        try:
            paid, yesterday = rules.settle(account_id)
            if paid:
                self._services.grant_items([(data.MUTUAL_AID_ITEM, paid)], popup=False)
                self._player.log(f"[gate] support reward paid to {account_id}: {paid} Mutual Aid Points")
            offered = rules.pool(self._services.lookups, account_id, self._seed)
            body = {"buddy_data": [{"element_id": element, "push_buddy": rows} for element, rows in sorted(offered.items())],
                    "stranger_help_cnt": rules.uses_today(account_id),    # the player's borrows, from anyone
                    "refresh_time": self._refresh_time or int(clock.time()), "yesterday_friend_point": yesterday,
                    "today_assist_cnt": rules.uses_today(account_id, "assist_used")}
            probe = test_rig.assist_counter_probe()
            if probe:
                body.update({name: int(value) for name, value in probe.items() if name in PROBED_COUNTERS})
            self._player.push("gs2c_assist_fight_data", body)
            self._player.log(f"[gate] pushed gs2c_assist_fight_data to {account_id} "
                             f"({sum(len(rows) for rows in offered.values())} support characters: "
                             f"{ {element: len(rows) for element, rows in offered.items()} }; "
                             f"stranger_help_cnt={body['stranger_help_cnt']} today_assist_cnt={body['today_assist_cnt']} "
                             f"yesterday_friend_point={body['yesterday_friend_point']})")
        except Exception as error:
            self._player.log(f"[gate] push assist pool failed: {error}")

    # Counts a borrow as a fight starts, then updates both players' screens and the owner's achievements.
    def count_borrow(self, team: dict) -> None:
        borrow = rules.count_borrow(self._player.account_id, team)
        if borrow is None:
            return
        self._player.log(f"[gate] support character {borrow.character} of {borrow.owner} used by {self._player.account_id} "
                         f"({borrow.uses} today by them, {borrow.lent} of the owner's units today): "
                         f"+{borrow.points} Mutual Aid Points earned today")
        self.push_pool()
        owner = directory.online_gate(borrow.owner)
        if owner is not None:
            owner.support.push_pool()
            owner.achievements.push_progress(data.LENT_ACHIEVEMENTS)

    # Picks the support character for a stage. A failure counts as refused.
    def _on_pick(self, request: Request) -> None:
        error_number = REFUSED
        try:
            saved, row, owner = rules.pick(self._services.lookups, self._player.account_id, self._seed, request.body or {})
            if saved:
                error_number = OK
            self._player.log(f"[gate] {request.name} {request.body or {}} -> {'ok' if saved else 'refused'}"
                             + (f" ({row['id']} of {owner})" if row else ""))
        except Exception as error:
            self._player.log(f"[gate] set_fight_assist_buddy failed: {error}")
        self._player.reply(request, {"errcode": error_number})

    # Mixes the offered characters again. The game's refresh cooldown is not enforced here.
    def _on_refresh(self, request: Request) -> None:
        self._seed += 1
        self._refresh_time = int(clock.time())
        self._player.reply(request, {"errcode": OK})
        self.push_pool()
