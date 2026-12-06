# Vision Expansion on the game server: claims Seer level rewards and sends which are claimed.

from typing import Callable

import state_store
from core import awards, item_ids
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.level_rewards import rules


# One player's Seer level rewards.
class LevelRewards:
    # `player` is the connection, and `seer_level` gives its Seer level.
    # The other two functions resend the bag and the currencies after a claim.
    # All three are passed in because they belong to other features.
    def __init__(self, player: Connection, seer_level: Callable[[], int], push_bag: Callable[[], None],
                 push_resources: Callable[[], None]) -> None:
        self._player = player                    # the connection these belong to
        self._seer_level = seer_level            # what a reward requires
        self._push_bag = push_bag                # shows new bag items
        self._push_resources = push_resources    # shows new currency amounts

    # Tells `router` which messages are these, so that the list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_activity_level_award_gain", self._on_claim)

    # Sends which rewards are claimed, at login and after a claim. An error is only logged.
    def push_list(self) -> None:
        try:
            claimed = state_store.get_level_awards_claimed(self._player.account_id)
            self._player.push("gs2c_activity_level_award", {"activity_id": rules.ACTIVITY_ID, "level_award_list": claimed})
            self._player.log(f"[gate] pushed gs2c_activity_level_award ({len(claimed)} claimed)")
        except Exception as error:
            self._player.log(f"[gate] push activity_level_award failed: {error}")

    # Claims one reward. Refused claims get no answer; failures are only logged.
    def _on_claim(self, request: Request) -> None:
        try:
            reward_id = request.body.get("level_award_id")
            row = rules.find(reward_id)
            if row is None:
                self._player.log(f"[gate] activity_level_award_gain REFUSED: unknown id={reward_id}")
                return
            if reward_id in state_store.get_level_awards_claimed(self._player.account_id):
                self._player.log(f"[gate] activity_level_award_gain REFUSED id={reward_id}: already claimed")
                return
            level = self._seer_level()
            if level < row["level"]:
                self._player.log(f"[gate] activity_level_award_gain REFUSED id={reward_id}: Seer level {level} < {row['level']}")
                return
            for item_id, count in row["items"]:
                item_ids.add_screen_reward(state_store, self._player.account_id, item_id, count)
            state_store.mark_level_award_claimed(self._player.account_id, reward_id)
            self._player.reply(request, {"errcode": OK})
            self._push_bag()
            self._push_resources()
            self.push_list()
            awards.show(self._player, [awards.entry(item_id, count) for item_id, count in row["items"]])
            self._player.log(f"[gate] {request.name} id={reward_id} (level {row['level']}) granted={row['items']}")
        except Exception as error:
            self._player.log(f"[gate] activity_level_award_gain failed: {error}")
