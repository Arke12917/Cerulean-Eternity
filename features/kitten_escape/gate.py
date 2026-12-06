# Enki's Great Escape on the game server: saves cleared and looked-at stages and sends the stages and tasks.

from typing import Callable

import state_store
from core import event_tasks
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.kitten_escape import rules


# One player's side of the kitten event.
class KittenEscape:
    # `player` is the connection; `push_task_list` resends the task list, which holds the stage tasks.
    def __init__(self, player: Connection, push_task_list: Callable[[], list]) -> None:
        self._player = player                    # the connection this belongs to
        self._push_task_list = push_task_list    # stage tasks appear in the shared task list

    # Tells `router` which messages are the event's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_kitten_escape_complete", self._on_cleared)
        router.add("c2gs_kitten_escape_clicked_red", self._on_seen)

    # The account's task list entries for the event.
    def task_entries(self) -> list:
        if not rules.CONFIG or not self._player.account_id:
            return []
        passed = state_store.get_kitten_stages_passed(self._player.account_id, rules.activity_id())
        return rules.task_entries(passed, state_store.get_enki_tasks_claimed(self._player.account_id))

    # Claims stage tasks among `task_ids`; returns ({item id: total}, claimed ids).
    def claim_tasks(self, task_ids: list) -> tuple[dict, list]:
        account_id = self._player.account_id
        if not account_id or not rules.CONFIG:
            return {}, []
        return rules.claim_tasks(account_id, task_ids,
                                 lambda item_id, count: event_tasks.add_to_account(state_store, account_id, item_id, count))

    # Sends every stage, at login. An error is only logged.
    def push_stages(self) -> None:
        if not rules.CONFIG or not self._player.account_id:
            return
        try:
            kittens = rules.stage_list(*self._progress())
            self._player.push("gs2c_kitten_escape_list", {"kittens": kittens})
            self._player.log(f"[gate] pushed gs2c_kitten_escape_list ({len(kittens)} stages)")
        except Exception as error:
            self._player.log(f"[gate] push kitten_escape_list failed: {error}")

    # Client messages

    # A stage was cleared (the game is trusted on the order). Unknown stages get no answer; failures are only logged.
    def _on_cleared(self, request: Request) -> None:
        try:
            stage_id = request.body.get("id")
            if stage_id not in rules.STAGES or not self._player.account_id:
                self._player.log(f"[gate] kitten_escape_complete REFUSED: unknown stage id={stage_id}")
                return
            state_store.mark_kitten_stage_passed(self._player.account_id, rules.activity_id(), stage_id)
            self._player.reply(request, {"errcode": OK})
            self._push_stage(stage_id)
            self._push_task_list()
            self._player.log(f"[gate] c2gs_kitten_escape_complete stage={stage_id} passed")
        except Exception as error:
            self._player.log(f"[gate] kitten_escape_complete failed: {error}")

    # A new stage was looked at. Unknown stages get no answer; failures are only logged.
    def _on_seen(self, request: Request) -> None:
        try:
            stage_id = request.body.get("id")
            if stage_id not in rules.STAGES or not self._player.account_id:
                return
            state_store.mark_kitten_stage_read(self._player.account_id, rules.activity_id(), stage_id)
            self._player.reply(request, {"errcode": OK})
            self._push_stage(stage_id)
        except Exception as error:
            self._player.log(f"[gate] kitten_escape_clicked_red failed: {error}")

    # Helpers

    # (cleared stage ids, looked-at stage ids).
    def _progress(self) -> tuple[set, set]:
        account_id = self._player.account_id
        return (state_store.get_kitten_stages_passed(account_id, rules.activity_id()),
                state_store.get_kitten_stages_read(account_id, rules.activity_id()))

    # Sends one stage again after it changed. An error is only logged.
    def _push_stage(self, stage_id: int) -> None:
        if not rules.CONFIG or not self._player.account_id:
            return
        try:
            stage = rules.STAGES.get(stage_id)
            if not stage:
                return
            kitten = rules.stage_entry(stage, *self._progress())
            self._player.push("gs2c_kitten_escape_update", {"kitten": kitten})
            self._player.log(f"[gate] pushed gs2c_kitten_escape_update {kitten}")
        except Exception as error:
            self._player.log(f"[gate] push kitten_escape_update failed: {error}")
