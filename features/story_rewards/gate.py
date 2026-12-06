# Memory of Babel Tower on the game server: claims story rewards and sends their states.

from typing import Callable

import state_store
from core import awards
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.story_rewards import rules


# One player's story rewards.
class StoryRewards:
    # `player` is the connection; the two functions resend the weapons and the bag, which belong to inventory.
    def __init__(self, player: Connection, push_weapons: Callable[[], None], push_bag: Callable[[], None]) -> None:
        self._player = player              # the connection these belong to
        self._push_weapons = push_weapons    # shows a new weapon
        self._push_bag = push_bag            # shows new bag items

    # Tells `router` which messages are these, so that the list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_activity_journey_gain", self._on_claim)

    # Sends every reward's state, at login and after a claim. An error is only logged.
    def push_list(self) -> None:
        try:
            finished, claimed = self._progress()
            entries = [{"id": journey["id"], "state": rules.state_of(journey, finished, claimed)} for journey in rules.JOURNEYS]
            self._player.push("gs2c_activity_journey_list", {"journeys": entries})
            self._player.log(f"[gate] pushed gs2c_activity_journey_list {entries}")
        except Exception as error:
            self._player.log(f"[gate] push activity_journey_list failed: {error}")

    # Claims one reward. Refused claims get no answer; failures are only logged.
    def _on_claim(self, request: Request) -> None:
        try:
            journey_id = request.body.get("id")
            journey = rules.find(journey_id)
            if journey is None:
                self._player.log(f"[gate] activity_journey_gain REFUSED: unknown id={journey_id}")
                return
            if journey_id in state_store.get_journeys_claimed(self._player.account_id):
                self._player.log(f"[gate] activity_journey_gain REFUSED id={journey_id}: already claimed")
                return
            if journey["node_id"] not in state_store.get_finished_node_ids(self._player.account_id):
                self._player.log(f"[gate] activity_journey_gain REFUSED id={journey_id}: node {journey['node_id']} not finished")
                return
            reward = self._give(journey)
            state_store.mark_activity_journey_claimed(self._player.account_id, journey_id)
            self._player.reply(request, {"errcode": OK})
            self.push_list()
            self._push_state(journey)
            if journey["award_type"] == rules.WEAPON_AWARD:
                self._push_weapons()
            else:
                self._push_bag()
            awards.show(self._player, [reward])
            self._player.log(f"[gate] {request.name} id={journey_id} ('{journey['chapter_name']}') granted={reward}")
        except Exception as error:
            self._player.log(f"[gate] activity_journey_gain failed: {error}")

    # Helpers

    # Gives the reward's weapon or bag item and returns its reward window line.
    def _give(self, journey: dict) -> dict:
        account_id = self._player.account_id
        if journey["award_type"] == rules.WEAPON_AWARD:
            weapon_uuid = state_store.add_instance(account_id, journey["weapon_id"], journey["buddy_id"])
            return awards.entry(journey["weapon_id"], journey["count"], weapon_uuid)
        state_store.add_bag_item(account_id, journey["item_id"], journey["count"])
        return awards.entry(journey["item_id"], journey["count"])

    # (finished story stages, claimed rewards).
    def _progress(self) -> tuple[set, set]:
        account_id = self._player.account_id
        return set(state_store.get_finished_node_ids(account_id)), set(state_store.get_journeys_claimed(account_id))

    # Sends one reward's new state. An error is only logged.
    def _push_state(self, journey: dict) -> None:
        try:
            state = rules.state_of(journey, *self._progress())
            self._player.push("gs2c_activity_journey_update", {"id": journey["id"], "state": state})
        except Exception as error:
            self._player.log(f"[gate] push activity_journey_update failed: {error}")
