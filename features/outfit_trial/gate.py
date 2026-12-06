# Outfit Trial on the game server: claims trial rewards and sends the trials' states.

from typing import Callable

import state_store
from core import awards, item_ids
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.outfit_trial import rules

# An outfit is owned once.
ONE = 1


# One player's outfit trials.
class OutfitTrial:
    # `player` is the connection. The functions show new outfits, the bag and the currencies, which belong to others.
    def __init__(self, player: Connection, push_outfits: Callable[[list], None], push_bag: Callable[[], None],
                 push_resources: Callable[[], None]) -> None:
        self._player = player                    # the connection these belong to
        self._push_outfits = push_outfits        # shows newly owned outfits
        self._push_bag = push_bag                # shows new bag items
        self._push_resources = push_resources    # shows new currency amounts

    # Tells `router` which messages are these, so that the list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_activity_fashion_probation_get_award", self._on_claim)

    # Sends every trial's state, at login.
    def push_all(self) -> None:
        for activity_id in rules.TRIALS:
            self.push_info(activity_id)

    # A stage was passed: sends the trials that use it.
    def stage_passed(self, episode_id: int) -> None:
        for activity_id, trial in rules.TRIALS.items():
            if trial["episode_id"] == episode_id:
                self.push_info(activity_id)

    # Sends one trial's two reward states. An error is only logged.
    def push_info(self, activity_id: int) -> None:
        trial = rules.TRIALS.get(activity_id)
        if not trial:
            return
        try:
            passed = trial["episode_id"] in state_store.get_episodes_passed(self._player.account_id)
            claimed = state_store.get_fashion_probation_claimed(self._player.account_id, activity_id)
            first, second = rules.reward_states(trial, passed, claimed)
            self._player.push("gs2c_activity_fashion_probation_info",
                              {"activity_id": activity_id, "state": first, "second_award_state": second})
            self._player.log(f"[gate] pushed gs2c_activity_fashion_probation_info activity_id={activity_id} "
                             f"state={first} second_award_state={second}")
        except Exception as error:
            self._player.log(f"[gate] push fashion_probation_info failed: {error}")

    # Claims one reward slot of a trial. Refused claims get no answer; failures are only logged.
    # Here the new state is sent before the answer.
    def _on_claim(self, request: Request) -> None:
        try:
            activity_id, slot = request.body.get("activity_id"), request.body.get("activity_arg")
            trial = rules.TRIALS.get(activity_id)
            if not trial:
                self._player.log(f"[gate] fashion_probation_get_award REFUSED: unknown activity_id={activity_id}")
                return
            claimed = state_store.get_fashion_probation_claimed(self._player.account_id, activity_id)
            passed = trial["episode_id"] in state_store.get_episodes_passed(self._player.account_id)
            reason = rules.refusal(trial, slot, claimed, passed)
            if reason:
                self._player.log(f"[gate] fashion_probation_get_award REFUSED: activity_id={activity_id} {reason}")
                return
            rewards = self._give(trial, slot)
            state_store.mark_fashion_probation_claimed(self._player.account_id, activity_id, slot)
            if slot == rules.ITEM_REWARD:
                self._push_bag()
                self._push_resources()
            self.push_info(activity_id)
            self._player.reply(request, {"errcode": OK})
            awards.show(self._player, rewards)
            self._player.log(f"[gate] {request.name} activity_id={activity_id} arg={slot} granted={rewards}")
        except Exception as error:
            self._player.log(f"[gate] activity_fashion_probation_get_award failed: {error}")

    # Gives a slot's reward; returns its reward window lines. The outfit is shown as soon as it is owned.
    def _give(self, trial: dict, slot: int) -> list:
        if slot == rules.ITEM_REWARD:
            for item_id, count in trial["award_items"]:
                item_ids.add_screen_reward(state_store, self._player.account_id, item_id, count)
            return [awards.entry(item_id, count) for item_id, count in trial["award_items"]]
        outfit = trial["second_award_item"]
        state_store.add_owned_fashion(self._player.account_id, outfit)
        self._push_outfits([outfit])
        return [awards.entry(outfit, ONE)]
