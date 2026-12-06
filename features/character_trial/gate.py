# Character Trial on the game server: claims trial rewards, saves read marks and sends the trial rows.

from typing import Callable

from core.connection import Connection
from core.router import Request, Router
from features.character_trial import rules

# "No source" in reward messages: the game shows the usual reward window.
NO_SOURCE = 0


# One player's character trials.
class CharacterTrial:
    # `player` is the connection; `grant_items` gives reward items, which belong to inventory.
    def __init__(self, player: Connection, grant_items: Callable) -> None:
        self._player = player              # the connection this belongs to
        self._grant_items = grant_items    # gives the reward items and shows them

    # Tells `router` which messages are the trial's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_get_probation_award", self._on_claim)
        router.add("c2gs_probation_buddy_state_change", self._on_seen)

    # Sends every running trial, at login. An error is only logged.
    def push_list(self) -> None:
        try:
            body = rules.list_body(self._player.account_id)
            self._player.push("gs2c_probation_buddy_list", body)
            self._player.log(f"[gate] pushed gs2c_probation_buddy_list ({len(body['probation_buddy_list'])} row(s))")
        except Exception as error:
            self._player.log(f"[gate] push probation_buddy_list failed: {error}")

    # A stage was passed: shows the new status of the trials that use it.
    def stage_passed(self, episode_id: int) -> None:
        for row_id in rules.rows_of_episode(episode_id):
            self._push_row(row_id)

    # Client messages

    # Claims a trial reward. The items are given before the answer.
    def _on_claim(self, request: Request) -> None:
        error_number, items = rules.NOT_RUNNING, []
        row_id = int(request.body.get("id") or 0)
        if self._player.account_id:
            error_number, items = rules.claim(self._player.account_id, row_id)
        if error_number == rules.OK:
            self._grant_items(items, source_system_id=NO_SOURCE)
            self._push_siblings(row_id)
        else:
            self._player.log(f"[gate] c2gs_get_probation_award id={request.body.get('id')} refused (errcode {error_number})")
        self._player.reply(request, {"errcode": error_number})

    # A trial was looked at. The updates are sent before the answer.
    def _on_seen(self, request: Request) -> None:
        row_id = int(request.body.get("id") or 0)
        error_number = rules.mark_read(self._player.account_id, row_id) if self._player.account_id else rules.NOT_RUNNING
        if error_number == rules.OK:
            self._push_siblings(row_id)
        self._player.reply(request, {"errcode": error_number})

    # Helpers

    # Sends the updates of every running trial of the same character.
    def _push_siblings(self, row_id: int) -> None:
        for sibling in rules.sibling_ids(row_id):
            self._push_row(sibling)

    # Sends one trial's update, if it is running. An error is only logged.
    def _push_row(self, row_id: int) -> None:
        try:
            body = rules.entry_for(self._player.account_id, row_id)
            if body:
                self._player.push("gs2c_update_probation_buddy_data", body)
        except Exception as error:
            self._player.log(f"[gate] push probation_update failed: {error}")
