# Stellar Resonance on the game server: sending the event screen and paying cleared stages.

from typing import Callable, NamedTuple, Optional

from core import task_states
from core.confirm import confirming
from core.connection import Connection
from core.router import Router
from features.stellar_resonance import data, rules


# What the event needs from the rest of the server.
class StellarServices(NamedTuple):
    push_progress: Callable     # sends a fight's result screen
    push_resources: Callable    # sends the currencies
    push_resource: Callable     # sends one currency's new amount
    push_task_list: Callable    # sends every task and returns them
    push_task: Callable         # shows one task


# One player's Stellar Resonance.
class StellarResonance:
    # `player` is the connection; `services` reaches the fight result and screens kept elsewhere.
    def __init__(self, player: Connection, services: StellarServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server
        self.multiple = 1            # the reward multiple picked when the current stage was started

    # Tells `router` which messages are the event's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_version_episode_red_status_update",
                   confirming(self._player, lambda body: None))    # a "new" dot was cleared, which is not saved

    # Every event task as the game's task list shows it.
    def task_entries(self) -> list:
        return rules.entries(self._player.account_id)

    # Claims the requested event tasks. Returns ({item: count}, claimed ids).
    def claim_tasks(self, task_ids: list) -> tuple[dict, list]:
        return rules.claim(self._player.account_id, task_ids)

    # The reward a stage's result screen lists, empty for other stages.
    def award_list(self, stage: int) -> list:
        if stage not in data.STAGES:
            return []
        item, count = rules.reward(stage, self.multiple)
        return [{"id": item, "count": count}]

    # Sends the event screen. An error is only logged.
    def push_data(self) -> None:
        try:
            slots = [rules.slot_entry(self._player.account_id, stage) for stage in data.SLOTS]
            self._player.push("gs2c_version_episode_data", {
                "id": data.ACTIVITY_ID, "status": data.ACTIVITY_OPEN, "episode_data": slots, "is_red": False})
            self._player.log(f"[gate] pushed gs2c_version_episode_data ({len(slots)} stages)")
        except Exception as error:
            self._player.log(f"[gate] push version_episode_data failed: {error}")

    # Sends one stage's slot. An error is only logged.
    def push_stage(self, stage: int) -> None:
        try:
            self._player.push("gs2c_update_version_episode_data",
                              {"episode_data": rules.slot_entry(self._player.account_id, stage)})
            self._player.log(f"[gate] pushed gs2c_update_version_episode_data (point_id={stage})")
        except Exception as error:
            self._player.log(f"[gate] push version_episode_update failed: {error}")

    # A stage was won in the fight server: pays it, sends the result and updates the screens and tasks.
    def stage_won(self, stage: int, elapsed_seconds: Optional[float] = None, damage_record: Optional[list] = None) -> None:
        info = data.STAGES.get(stage)
        if not info or not self._player.account_id:
            return
        item, count, total = rules.record_clear(self._player.account_id, stage, self.multiple)
        try:
            self._services.push_progress(info["tower_id"], point_win_result=True, elapsed_time=elapsed_seconds,
                                         damage_record=damage_record)
        except Exception as error:
            self._player.log(f"[gate] VERSION_EPISODE result tower_progress push failed: {error}")
        self.push_stage(stage)
        self._services.push_resources()
        self._services.push_resource(item)
        self._player.log(f"[gate] VERSION_EPISODE cleared: point={stage} ({info['name']} {info['difficulty']}) "
                         f"-- granted {count}x item {item}, lifetime_coin_earned now {total}")
        try:
            for task in self._services.push_task_list():
                if task["id"] in data.TASKS and task["state"] == task_states.CLAIMABLE:
                    self._services.push_task(task)
        except Exception as error:
            self._player.log(f"[gate] VERSION_EPISODE task refresh failed: {error}")
