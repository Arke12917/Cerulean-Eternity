# The Summer Feast Stall on the game server: saves scores, sells station upgrades and sends the stall.

from typing import Callable, NamedTuple

import state_store
from core import event_tasks, item_ids
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.barbecue_stall import rules

# "Refused". Not in the game's error table, so the game only sees a failure.
REFUSED = 1
# What the account looks like to the stall before login: nothing scored, upgraded or claimed.
NOTHING_SAVED = {"episodes": {}, "sys_lv": {}, "finished_sys_task_ids": [], "lifetime_score": 0}


# What the stall uses of other features.
class StallServices(NamedTuple):
    push_task_list: Callable       # resends the task list and returns it
    push_task_info: Callable       # shows one task from that list
    push_bag: Callable             # resends the bag
    push_resources: Callable       # resends currency amounts
    push_resource: Callable        # resends one currency by item id
    push_item_counts: Callable     # resends the counts of some items, by id


# One player's stall.
class BarbecueStall:
    # `player` is the connection; `services` is what the stall needs from tasks and inventory.
    def __init__(self, player: Connection, services: StallServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the parts of other features the stall uses

    # Tells `router` which messages are the stall's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_barbecue_stall_game_set_score", self._on_score)
        router.add("c2gs_barbecue_stall_update_sys_grade", self._on_upgrade)

    # The account's task list entries for the stall.
    def task_entries(self) -> list:
        if not rules.TASKS or not self._player.account_id:
            return []
        state = state_store.get_barbecue_state(self._player.account_id)
        return rules.task_entries(state, state_store.get_barbecue_tasks_claimed(self._player.account_id))

    # Claims stall tasks among `task_ids`; returns ({item id: total}, claimed ids).
    def claim_tasks(self, task_ids: list) -> tuple[dict, list]:
        if not self._player.account_id or not rules.TASKS:
            return {}, []
        account_id = self._player.account_id
        return rules.claim_tasks(account_id, task_ids,
                                 lambda item_id, count: event_tasks.add_to_account(state_store, account_id, item_id, count))

    # Sends the whole stall, at login. An error is only logged.
    def push_stall(self) -> None:
        try:
            state = self._state()
            stages = rules.stage_list(state)
            self._player.push("gs2c_activity_barbecue_episode_data", {
                "activity_id": rules.ACTIVITY_ID, "episode_data": stages, "sys_data": rules.station_list(state),
                "finish_sys_task_id": [int(i) for i in state["finished_sys_task_ids"]]})
            self._player.log(f"[gate] pushed gs2c_activity_barbecue_episode_data ({len(stages)} episodes)")
        except Exception as error:
            self._player.log(f"[gate] push barbecue_data failed: {error}")

    # Client messages

    # A stage was played. The score is kept as the stage's best and added to the total score.
    def _on_score(self, request: Request) -> None:
        stage_id = request.body.get("episode_id")
        score = int(request.body.get("score") or 0)
        number = OK
        if stage_id not in rules.STAGES:
            number = REFUSED
            self._player.log(f"[gate] {request.name}: unknown episode {stage_id} -- rejecting")
        elif self._player.account_id:
            best, new_best = state_store.set_barbecue_episode_score(self._player.account_id, stage_id, score)
            total = state_store.add_barbecue_lifetime_score(self._player.account_id, score)
            self._player.log(f"[gate] {request.name} episode={stage_id} score={score} best={best} new_best={new_best} total={total}")
        self._player.reply(request, {"errcode": number})
        if number == OK and self._player.account_id:
            self._push_stage(stage_id)
            event_tasks.show_claimable((rules,), self._services.push_task_list, self._services.push_task_info, self._player.log)

    # Buys a station upgrade.
    def _on_upgrade(self, request: Request) -> None:
        upgrade_id = request.body.get("sys_task_id")
        upgrade = rules.UPGRADES.get(upgrade_id)
        number = OK
        if not upgrade:
            number = REFUSED
            self._player.log(f"[gate] {request.name}: unknown sys_task_id {upgrade_id} -- rejecting")
        elif self._player.account_id:
            number = self._buy_upgrade(upgrade_id, upgrade)
        self._player.reply(request, {"errcode": number})
        if number == OK and self._player.account_id:
            self._push_station(upgrade["sys_id"], upgrade["after_grade"], upgrade_id)
            self._push_spent(upgrade["cost_item"])

    # Helpers

    # The saved stall, or an empty one before login.
    def _state(self) -> dict:
        return state_store.get_barbecue_state(self._player.account_id) if self._player.account_id else NOTHING_SAVED

    # Takes the cost and raises the station if allowed and affordable. Returns the error number for the answer.
    def _buy_upgrade(self, upgrade_id: int, upgrade: dict) -> int:
        account_id = self._player.account_id
        refusal = rules.upgrade_refusal(state_store.get_barbecue_state(account_id), upgrade_id, upgrade)
        if refusal:
            self._player.log(f"[gate] stall upgrade REFUSED sys_task_id={upgrade_id}: {refusal}")
            return REFUSED
        item_id, cost = upgrade["cost_item"], upgrade["cost_count"]
        if item_id <= item_ids.LAST_CURRENCY_ID:
            owned = state_store.get_res_amounts(account_id).get(item_id, 0)
        else:
            owned = state_store.get_bag_items(account_id).get(item_id, {}).get("count", 0)
        if owned < cost:
            self._player.log(f"[gate] stall upgrade REFUSED sys_task_id={upgrade_id}: need {cost} of item {item_id}, has {owned}")
            return REFUSED
        if item_id <= item_ids.LAST_CURRENCY_ID:
            state_store.add_res_amount(account_id, item_id, -cost)
        else:
            state_store.consume_bag_item(account_id, item_id, cost)
        state_store.set_barbecue_sys_lv(account_id, upgrade["sys_id"], upgrade["after_grade"])
        state_store.mark_barbecue_sys_task_finished(account_id, upgrade_id)
        self._player.log(f"[gate] stall upgrade {upgrade_id}: station {upgrade['sys_id']} -> lv{upgrade['after_grade']}, "
                         f"spent {cost}x item {item_id}")
        return OK

    # Sends one stage again after a score. An error is only logged.
    def _push_stage(self, stage_id: int) -> None:
        try:
            stage = rules.STAGES.get(stage_id)
            if not stage:
                return
            self._player.push("gs2c_activity_update_barbecue_episode_data",
                              {"activity_id": rules.ACTIVITY_ID, "episode_data": rules.stage_entry(self._state(), stage_id, stage)})
        except Exception as error:
            self._player.log(f"[gate] push barbecue_episode_update failed: {error}")

    # Sends one station's new level and the upgrade just done. An error is only logged.
    def _push_station(self, station_id: int, level: int, upgrade_id: int) -> None:
        try:
            self._player.push("gs2c_barbecue_stall_update_sys_data", {
                "activity_id": rules.ACTIVITY_ID, "sys_data": {"id": station_id, "lv": level},
                "finish_sys_task_id": [upgrade_id] if upgrade_id else []})
        except Exception as error:
            self._player.log(f"[gate] push barbecue_sys_data failed: {error}")

    # Shows what an upgrade spent: the currency amounts, or the bag, then that item's new count.
    def _push_spent(self, item_id: int) -> None:
        if item_id <= item_ids.LAST_CURRENCY_ID:
            self._services.push_resources()
            self._services.push_resource(item_id)
        else:
            self._services.push_bag()
        self._services.push_item_counts([item_id])
