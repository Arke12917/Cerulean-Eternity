# Counting stamina spent on stages on the game server. No stamina is taken: only the counts are kept.

from typing import Callable, NamedTuple

import state_store
from core.connection import Connection
from features.achievements import rules as achievement_rules
from features.battle_pass import rules as battle_pass_rules
from features.inventory import data as inventory_data
from features.stage_flow import data as stage_flow_data
from features.stamina import data


# What counting spent stamina touches.
class StaminaServices(NamedTuple):
    count_pass_task: Callable      # (condition, amount, item=) counts towards the battle pass tasks
    push_achievements: Callable    # re-sends achievements of the given conditions
    count_event: Callable          # (amount) counts the Clarity towards the Anchirp! Strike! event's tasks


# One player's stamina use.
class StaminaUse:
    # `player` is the connection; `services` reaches the battle pass and achievements.
    def __init__(self, player: Connection, services: StaminaServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # what counts it

    # Counts the stamina of entering a stage `multi` times; stages without a cost count nothing.
    def count_stage(self, point_id: int, multi: int = 1) -> None:
        try:
            row = data.COSTS.get(int(point_id or 0))
        except (TypeError, ValueError):
            row = None
        if row:
            first, repeat = row["cost"]
            self._count((first if row["type"] == data.VERSION_EPISODE else repeat) * max(1, int(multi)))

    # Counts the stamina of a story stage: its first clear cost until it is finished, then its repeat cost.
    def count_story_stage(self, stage) -> None:
        row = stage_flow_data.STAGE_REWARDS.get(int(stage or 0)) if self._player.account_id else None
        if row:
            first = int(stage) not in set(state_store.get_finished_node_ids(self._player.account_id))
            self._count(row["cost"] if first else row["repeat_cost"])

    # Adds to the battle pass tasks and the achievement counting spent stamina.
    def _count(self, cost: int) -> None:
        if not cost or cost <= 0:
            return
        self._services.count_pass_task(battle_pass_rules.COND_COST_ITEM, cost, item=inventory_data.CLARITY_ITEM)
        self._services.count_event(cost)
        if self._player.account_id:
            achievement_rules.bump(self._player.account_id, data.SPENT_COUNTER, cost)
            self._services.push_achievements(data.SPENT_ACHIEVEMENTS)
