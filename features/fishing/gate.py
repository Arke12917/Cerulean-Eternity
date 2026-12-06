# Fishing Under the Stars on the game server: saves stage results and sends the stages and tasks.

from typing import Callable

import state_store
from core import event_tasks
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.fishing import rules

# The answer to a stage the event does not have. This project answers a refused request with 1 everywhere.
REFUSED = 1


# One player's fishing event.
class Fishing:
    # `player` is the connection; the two functions resend the task list and show one task, which belong to tasks.
    def __init__(self, player: Connection, push_task_list: Callable[[], list], push_task_info: Callable) -> None:
        self._player = player                    # the connection this belongs to
        self._push_task_list = push_task_list    # the shared task list holds the fishing tasks
        self._push_task_info = push_task_info    # shows a task that can now be claimed

    # Tells `router` which messages are the event's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_activity_pass_fish_game_episode", self._on_result)

    # The account's task list entries for the event.
    def task_entries(self) -> list:
        if not rules.TASKS or not self._player.account_id:
            return []
        claimed = state_store.get_fish_game_tasks_claimed(self._player.account_id)
        return rules.task_entries(state_store.get_fish_game_episodes(self._player.account_id), claimed)

    # Claims fishing tasks among `task_ids`; returns ({item id: total}, claimed ids).
    def claim_tasks(self, task_ids: list) -> tuple[dict, list]:
        account_id = self._player.account_id
        if not account_id or not rules.TASKS:
            return {}, []
        return rules.claim_tasks(account_id, task_ids,
                                 lambda item_id, count: event_tasks.add_to_account(state_store, account_id, item_id, count))

    # Sends every stage, at login. An error is only logged.
    def push_stages(self) -> None:
        try:
            if not self._player.account_id or not rules.CONFIG:
                return
            episodes = state_store.get_fish_game_episodes(self._player.account_id)
            stages = rules.stage_list(episodes)
            self._player.push("gs2c_activity_fish_game_data", {"activity_id": rules.CONFIG["activity_id"], "fish_episode": stages})
            self._player.log(f"[gate] pushed gs2c_activity_fish_game_data ({len(stages)} stages, {len(episodes)} played)")
        except Exception as error:
            self._player.log(f"[gate] push fish_game_data failed: {error}")

    # Client messages

    # A stage was played. The game's own field names are misspelled: "soce" is the score, "finsh_star" the stars earned.
    # An unknown stage is refused and nothing is saved.
    # Any failure, even in the task refresh, leaves the request unanswered.
    def _on_result(self, request: Request) -> None:
        try:
            stage_id = int(request.body.get("episode_id"))
            score = int(request.body.get("soce") or 0)
            stars = [int(star) for star in (request.body.get("finsh_star") or [])]
            if stage_id not in rules.STAGES:
                self._player.log(f"[gate] {request.name}: unknown episode_id={stage_id}, refused")
                self._player.reply(request, {"errcode": REFUSED})
                return
            if self._player.account_id:
                result = state_store.set_fish_game_episode(self._player.account_id, stage_id, score, stars, bool(stars))
                self._push_stage(result)
                event_tasks.show_ready((rules,), self._push_task_list, self._push_task_info)
            self._player.reply(request, {"errcode": OK})
            self._player.log(f"[gate] {request.name} episode_id={stage_id} score={score} stars={stars}")
        except Exception as error:
            self._player.log(f"[gate] activity_pass_fish_game_episode failed: {error}")

    # Helpers

    # Sends one stage's saved result. An error is only logged.
    def _push_stage(self, result: dict) -> None:
        try:
            self._player.push("gs2c_activity_update_fish_game_episode_data",
                              {"episode_data": rules.stage_entry(result["episode_id"], result)})
        except Exception as error:
            self._player.log(f"[gate] push fish_game_episode_update failed: {error}")
