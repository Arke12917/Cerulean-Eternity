# The new player tasks on the game server: their list entries and claims, and the phase rewards.

from typing import Callable

import state_store
from core import awards
from core.confirm import confirming
from core.connection import Connection
from core.router import Router
from features.new_player_tasks import rules


# One player's new player tasks.
class NewPlayerTasks:
    # `player` is the connection; `records` is what other systems know about stages.
    # `push_bag` and `push_resources` send the bag and the currencies.
    def __init__(self, player: Connection, records: rules.StageRecords, push_bag: Callable, push_resources: Callable) -> None:
        self._player = player                    # the connection this belongs to
        self._records = records                  # stage progress kept elsewhere
        self._push_bag = push_bag                # sends the bag after a phase reward
        self._push_resources = push_resources    # sends the currencies, since a reward can be a key

    # Tells `router` which messages are about phases, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_task_group_submit", confirming(self._player, self._claim_phase))

    # (progress, complete) for one task, which achievements also use.
    def progress(self, task: dict) -> tuple[int, bool]:
        return rules.progress(self._player.account_id, task, self._records)

    # Every task as the game's task list shows it.
    def task_entries(self) -> list:
        return rules.entries(self._player.account_id, self._records)

    # Claims the requested tasks. Returns ({item: count}, claimed ids).
    def claim_tasks(self, task_ids: list) -> tuple[dict, list]:
        return rules.claim(self._player.account_id, task_ids, self._records)

    # Sends the phases shown. An error is only logged.
    def push_phases(self) -> None:
        try:
            shown = rules.phase_states(self._player.account_id)
            self._player.push("gs2c_task_group_list", {"task_group_list": shown})
            self._player.log(f"[gate] pushed gs2c_task_group_list ({len(shown)} phase(s) unlocked)")
        except Exception as error:
            self._player.log(f"[gate] push task_group_list failed: {error}")

    # Sends which phase rewards were claimed. An error is only logged.
    def push_claimed_phases(self) -> None:
        try:
            claimed = state_store.get_newbie_task_groups_claimed(self._player.account_id)
            self._player.push("gs2c_task_group_award_list", {"group_ids": claimed})
            self._player.log(f"[gate] pushed gs2c_task_group_award_list ({len(claimed)} claimed)")
        except Exception as error:
            self._player.log(f"[gate] push task_group_award_list failed: {error}")

    # Claims a phase reward if it is the next one; the screens are updated. A refusal is only logged.
    def _claim_phase(self, body: dict) -> None:
        phase = body.get("id")
        expected = rules.next_phase(self._player.account_id)
        if phase != expected:
            self._player.log(f"[gate] c2gs_task_group_submit: rejected id={phase} (expected {expected})")
            return
        state_store.mark_newbie_task_group_claimed(self._player.account_id, phase)
        self._player.log(f"[gate] c2gs_task_group_submit: claimed phase {phase}")
        self._give_phase_reward(phase)
        self.push_phases()
        self.push_claimed_phases()

    # Gives a phase's reward, sends the bag and the currencies and shows the reward window.
    def _give_phase_reward(self, phase: int) -> None:
        given = rules.grant_phase_reward(self._player.account_id, phase)
        if given is None:
            self._player.log(f"[gate] no reward in the table for new player phase {phase}")
            return
        self._player.log(f"[gate] granted task_group {phase} award: {given}")
        self._push_bag()
        self._push_resources()
        if given:
            awards.show(self._player, [awards.entry(item, count) for item, count in given])
