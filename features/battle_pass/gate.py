# The battle pass on the game server: claims, level buying and paid tiers, and sends the pass and its tasks.

from typing import Callable, NamedTuple, Optional

import state_store
from core import awards
from core.connection import Connection
from core.router import Request, Router
from features.battle_pass import rules
from features.achievements import rules as achievements
from features.multiverse import rules as multiverse


# What the battle pass uses of other features.
class BattlePassServices(NamedTuple):
    grant_items: Callable             # gives reward items and shows them
    push_task: Callable               # sends one task's state
    refresh_achievements: Callable    # re-checks achievements now, after battle pass tasks completed
    push_resources: Callable          # resends currency amounts
    push_resource: Callable           # resends one currency by item id


# One player's battle pass.
class BattlePass:
    # `player` is the connection; `services` is what the pass uses of others.
    def __init__(self, player: Connection, services: BattlePassServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # items, tasks, achievements and currencies

    # Tells `router` which messages are the pass's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_get_battle_pass_lv_reward", self._on_claim_levels)
        router.add("c2gs_one_touch_get_battle_pass_reward", self._on_claim_levels)
        router.add("c2gs_get_battle_pass_special_reward", self._on_choose_reward)
        router.add("c2gs_battle_pass_circulate_reward", self._on_repeating_reward)
        router.add("c2gs_buy_battle_pass_grade", self._on_buy_levels)
        router.add("c2gs_get_battle_pass_task_reward", self._on_claim_all_tasks)

    # Pushes

    # Sends the pass and the day's random tasks at login, counting the login.
    # If anything fails, the game is told that there is no pass.
    def push_pass(self) -> None:
        account_id = self._player.account_id
        if account_id:
            try:
                pass_state, tasks = rules.load(account_id)
                rules.on_login(tasks)
                rules.set_value(tasks, rules.COND_PVP_STARS, multiverse.best_cycle_stars(multiverse.load(account_id)["pvp"]))
                # The season's spending task counts only what is spent after the first login of the season.
                spent = state_store.get_res_spent(account_id, rules.SEAL_OF_FATE_ITEM)
                tasks.setdefault("spent_base", {}).setdefault(str(rules.SEAL_OF_FATE_ITEM), spent)
                rules.save(account_id, pass_state, tasks)
                self._push_data(pass_state)
                self._player.push("gs2c_daily_random_task", rules.random_task_body())
                self._player.log(f"[gate] pushed gs2c_battle_passport_data season={rules.SEASON['id']} lv={pass_state['lv']} "
                                 f"exp={pass_state['exp']} senior={pass_state['senior']} special={pass_state['special']}")
                return
            except Exception as error:
                self._player.log(f"[gate] battle pass push failed ({error}); falling back to 'no active pass'")
        self._push_closed()

    # Every offered task for the full task list, or none before login.
    def task_entries(self) -> list:
        if not self._player.account_id:
            return []
        _pass_state, tasks = rules.load(self._player.account_id)
        return rules.task_entries(tasks)

    # Sends the "there is no pass" state.
    def _push_closed(self) -> None:
        try:
            self._player.push("gs2c_battle_passport_data",
                              {"id": 0, "exp": 0, "lv": 0, "is_senior": False, "is_special": False, "reward_id": [],
                               "senior_reward_id": [], "exp_week_get": 0, "status": 0, "select_reward_id": [],
                               "special_select_reward_id": []})
            self._player.log("[gate] pushed gs2c_battle_passport_data (id=0, no active pass)")
        except Exception as error:
            self._player.log(f"[gate] push battle_passport_data failed: {error}")

    # Sends the whole pass.
    def _push_data(self, pass_state: dict) -> None:
        self._player.push("gs2c_battle_passport_data", rules.data_body(pass_state))

    # Sends the level and experience.
    def _push_level(self, pass_state: dict) -> None:
        self._player.push("gs2c_update_battle_passport_exp_lv", rules.exp_body(pass_state))

    # Sends the tasks `task_ids` (all offered ones if not given), then counts them for achievements.
    def _push_tasks(self, tasks: dict, task_ids: Optional[list] = None) -> None:
        for task_id in (task_ids if task_ids is not None else rules.task_ids()):
            self._services.push_task(rules.task_entry(tasks, task_id))
        self._note_achievements(tasks)

    # Achievements count completed battle pass tasks. A failure is only logged.
    def _note_achievements(self, tasks: dict) -> None:
        try:
            if self._player.account_id and achievements.note_battle_pass(self._player.account_id, tasks):
                self._services.refresh_achievements()
        except Exception as error:
            self._player.log(f"[gate] battle pass achievement note failed: {error}")

    # Counting, called by other features

    # Counts `amount` more of a task type's activity (`item` for spending tasks). A failure is only logged.
    def count(self, task_type: int, amount: int = 1, item: Optional[int] = None) -> None:
        self._record(lambda tasks: rules.on_event(tasks, task_type, amount, item), f"event {task_type}")

    # Raises a task type's progress to `value`. A failure is only logged.
    def raise_to(self, task_type: int, value: int) -> None:
        self._record(lambda tasks: rules.set_value(tasks, task_type, value), f"value {task_type}")

    # Applies `change` to the tasks; saves and sends them if any changed.
    def _record(self, change: Callable, what: str) -> None:
        account_id = self._player.account_id
        if not account_id:
            return
        try:
            pass_state, tasks = rules.load(account_id)
            changed = change(tasks)
            if changed:
                rules.save(account_id, pass_state, tasks)
                self._push_tasks(tasks, changed)
        except Exception as error:
            self._player.log(f"[gate] battle pass {what} failed: {error}")

    # Updates the season's total-spending task for `item`. A failure is only logged.
    def sync_spent(self, item: int) -> None:
        account_id = self._player.account_id
        if not account_id:
            return
        try:
            pass_state, tasks = rules.load(account_id)
            spent = state_store.get_res_spent(account_id, item)
            baseline = tasks.setdefault("spent_base", {}).setdefault(str(item), spent)
            changed = rules.set_value(tasks, rules.COND_COST_HISTORY, spent - baseline, item)
            rules.save(account_id, pass_state, tasks)    # saved even without changes, to keep a new baseline
            if changed:
                self._push_tasks(tasks, changed)
        except Exception as error:
            self._player.log(f"[gate] battle pass spend sync failed: {error}")

    # Claims and purchases

    # Claims tasks named in the task screen's own claim message, which belongs to the task list.
    def claim_tasks(self, task_ids: list) -> None:
        pass_state, tasks = rules.load(self._player.account_id)
        items = []
        for task_id in task_ids:
            error_number, task_items = rules.claim_task(pass_state, tasks, task_id)
            if not error_number:
                items += task_items
        rules.save(self._player.account_id, pass_state, tasks)
        self._grant(items)
        self._push_level(pass_state)
        self._push_tasks(tasks)
        self._player.log(f"[gate] battle pass tasks claimed {task_ids}: grants={items} lv={pass_state['lv']} "
                         f"exp={pass_state['exp']} week_exp={pass_state['week_exp']}")

    # Unlocks the paid tier of a store product, for the recharge command. Returns what to tell the player.
    def buy_by_key(self, product_key: Optional[str]) -> str:
        tier = rules.tier_for_key(product_key)
        if tier is None or not self._player.account_id:
            return f"unknown battle pass product {product_key!r}"
        pass_state, tasks = rules.load(self._player.account_id)
        error_number, items, experience = rules.buy_tier(pass_state, tier)
        if error_number:
            return f"already owned (tier {tier})"
        rules.save(self._player.account_id, pass_state, tasks)
        self._grant(items)
        self._push_data(pass_state)
        self._push_level(pass_state)
        self._player.log(f"[gate] battle pass tier {tier} unlocked via {product_key}: grants={items} exp+{experience}")
        return "ok"

    # One level, or all at once. Without the paid track the rewards show in the pass's own panel.
    def _on_claim_levels(self, request: Request) -> None:
        pass_state, tasks = rules.load(self._player.account_id)
        level = (request.body or {}).get("lv")
        if request.name == "c2gs_get_battle_pass_lv_reward":
            error_number, items = rules.claim_level(pass_state, level)
        else:
            error_number, items = rules.claim_all_levels(pass_state)
        if not error_number:
            rules.save(self._player.account_id, pass_state, tasks)
        self._player.reply(request, {"errcode": error_number, "reward_id": list(pass_state["claimed"]),
                                     "senior_reward_id": list(pass_state["claimed_senior"])})
        if items:
            self._grant(items, awards.NO_SOURCE if pass_state["senior"] else awards.FROM_BATTLE_PASS)
        if request.name != "c2gs_get_battle_pass_lv_reward":
            # The game's claim-all button ignores the answer, so its list of claimed levels stays old and a later click on
            # a level (to pick its choose-one reward) asks for a claim the server refuses. Sending the pass fixes that.
            self._push_data(pass_state)
        self._player.log(f"[gate] {request.name} lv={level} err={error_number} grants={items}")

    # A choose-one reward.
    def _on_choose_reward(self, request: Request) -> None:
        body = request.body or {}
        pass_state, tasks = rules.load(self._player.account_id)
        paid_track = bool(body.get("is_senior"))
        error_number, items = rules.select_reward(pass_state, body.get("lv"), body.get("reward_id"), paid_track)
        if not error_number:
            rules.save(self._player.account_id, pass_state, tasks)
        taken = list(pass_state["sel_senior" if paid_track else "sel"])
        self._player.reply(request, {"errcode": error_number, "special_reward_id": taken})
        if items:
            self._grant(items)
        self._player.log(f"[gate] {request.name} {request.body} err={error_number} grants={items}")

    # The reward the highest level repeats.
    def _on_repeating_reward(self, request: Request) -> None:
        pass_state, tasks = rules.load(self._player.account_id)
        error_number, items = rules.claim_circulate(pass_state)
        if not error_number:
            rules.save(self._player.account_id, pass_state, tasks)
            self._push_level(pass_state)
        self._player.reply(request, {"errcode": error_number})
        if not error_number:
            self._grant(items)
        self._player.log(f"[gate] {request.name} err={error_number} grants={items}")

    # Levels bought with the season's currency.
    def _on_buy_levels(self, request: Request) -> None:
        account_id = self._player.account_id
        pass_state, tasks = rules.load(account_id)
        currency = rules.SEASON["cost_item"]
        count = (request.body or {}).get("count")
        balance = state_store.get_res_amounts(account_id).get(currency, 0)
        error_number, cost = rules.buy_levels(pass_state, count, balance)
        if not error_number:
            state_store.add_res_amount(account_id, currency, -cost)
            rules.save(account_id, pass_state, tasks)
            self._push_level(pass_state)
            self._services.push_resources()
            self._services.push_resource(currency)
        self._player.reply(request, {"errcode": error_number})
        self._player.log(f"[gate] {request.name} count={count} err={error_number} cost={cost} lv={pass_state['lv']}")

    # Every claimable task at once.
    def _on_claim_all_tasks(self, request: Request) -> None:
        pass_state, tasks = rules.load(self._player.account_id)
        claimed, items = rules.claim_all_tasks(pass_state, tasks)
        rules.save(self._player.account_id, pass_state, tasks)
        self._push_level(pass_state)
        self._push_tasks(tasks)
        self._player.reply(request, {"errcode": rules.OK})
        self._grant(items)
        self._player.log(f"[gate] {request.name} claimed={claimed} grants={items} lv={pass_state['lv']} exp={pass_state['exp']}")

    # Helpers

    # Gives reward items, shown in the usual reward window unless another `source` is named.
    def _grant(self, items: list, source: int = awards.NO_SOURCE) -> None:
        self._services.grant_items(items, source_system_id=source)
