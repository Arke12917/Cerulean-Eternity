# Anchirp! Strike! on the game server: takes shots, gives prizes and sends the board.

from typing import Callable

import clock
import state_store
from core import daily_reset, event_tasks
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.shooting_game import rules

# "No source" in reward messages: the game shows the usual reward window.
NO_SOURCE = 0
# "No bag entry" in reward messages.
NO_BAG_ID = 0


# One player's shooting game.
class ShootingGame:
    # `player` is the connection.
    # The first two functions resend the bag and currencies after a shot, which belong to inventory.
    # `push_task` shows one task's new state, which belongs to the task list.
    def __init__(self, player: Connection, push_bag: Callable[[], None], push_resources: Callable[[], None],
                 push_task: Callable[[dict], None]) -> None:
        self._player = player                    # the connection this belongs to
        self._push_bag = push_bag                # shows the new bag contents
        self._push_resources = push_resources    # shows the new currency amounts
        self._push_task = push_task              # shows a task that has just become claimable

    # Tells `router` which messages are the game's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_activity_shooting_game_shoot", self._on_shot)
        router.add("c2gs_activity_shooting_game_record", self._on_record)

    # The account's task list entries for the event.
    def task_entries(self) -> list:
        if not rules.CONFIG:
            return []
        logged_in = bool(self._player.account_id)
        claimed_day = state_store.get_daily_login_claimed_day(self._player.account_id) if logged_in else None
        counts = state_store.get_shooting_counts(self._player.account_id) if logged_in else {}
        claimed = state_store.get_shooting_tasks_claimed(self._player.account_id) if logged_in else set()
        return rules.task_entries(claimed_day, self._today(), logged_in, counts, claimed)

    # Claims the tasks among `task_ids` that are ready: the daily login task once a day, and each finished counter task once.
    # Returns ({item id: total}, claimed ids).
    def claim_tasks(self, task_ids: list) -> tuple[dict, list]:
        account_id = self._player.account_id
        if not rules.CONFIG or not account_id:
            return {}, []
        totals: dict[int, int] = {}
        claimed: list = []
        login = rules.CONFIG.get("daily_login_task")
        if login and login["id"] in task_ids and state_store.get_daily_login_claimed_day(account_id) != self._today():
            self._give_task_items(login, totals)
            state_store.mark_daily_login_claimed(account_id, self._today())
            claimed.append(login["id"])
        counts = state_store.get_shooting_counts(account_id)
        for task in rules.claimable_counter_tasks(task_ids, counts, state_store.get_shooting_tasks_claimed(account_id)):
            self._give_task_items(task, totals)
            state_store.mark_shooting_task_claimed(account_id, task["id"])
            claimed.append(task["id"])
        return totals, claimed

    # Counts `amount` Clarity spent on stages towards the event's tasks.
    def count_clarity(self, amount: int) -> None:
        self._count(rules.CLARITY_COUNTER, amount)

    # Counts one more completed building commission towards the event's tasks.
    def count_commission(self) -> None:
        self._count(rules.COMMISSION_COUNTER, 1)

    # Adds to a counter and shows each task it completes. A failure is only logged: the action that counted is done.
    def _count(self, counter: str, amount: int) -> None:
        account_id = self._player.account_id
        if not rules.CONFIG or not account_id or amount <= 0:
            return
        try:
            before = state_store.get_shooting_counts(account_id).get(counter, 0)
            state_store.add_shooting_count(account_id, counter, amount)
            for task in rules.completed_by(counter, before, before + amount):
                self._push_task(rules.counter_entry(task, before + amount, False))
        except Exception as error:
            self._player.log(f"[gate] shooting game count of {counter} failed: {error}")

    # Sends today's board, at login. An error is only logged.
    def push_board(self) -> None:
        if not rules.CONFIG:
            return
        try:
            targets = [rules.target_view(target) for target in self._targets()]
            self._player.push("gs2c_activity_shooting_game_info",
                              {"activity_id": rules.CONFIG["activity_id"], "shooting_target_list": targets})
            self._player.log(f"[gate] pushed gs2c_activity_shooting_game_info ({len(targets)} targets)")
        except Exception as error:
            self._player.log(f"[gate] push shooting_game_info failed: {error}")

    # Client messages

    # One shot. Refused shots (no target left, not enough ammunition) get no answer; failures are only logged.
    def _on_shot(self, request: Request) -> None:
        try:
            if not rules.CONFIG or not self._player.account_id:
                return
            kind = request.body.get("type", rules.RANDOM_SHOT)
            targets = self._targets()
            hit = rules.hit_by(targets, kind, request.body.get("target_index"))
            if hit is None:
                self._player.log(f"[gate] shooting_game_shoot REFUSED: no valid target (type={kind})")
                return
            if not self._pay(kind):
                return
            hit["is_invalid"] = True
            state_store.set_shooting_game_targets(self._player.account_id, targets, self._today())
            awards = self._give_prizes(kind, hit)
            self._player.reply(request, {"errcode": OK, "index": hit["index"]})
            self._push_hit(hit)
            self._push_bag()
            self._push_resources()
            self._push_awards(awards)
            self._player.log(f"[gate] {request.name} type={kind} hit_index={hit['index']} granted={awards}")
        except Exception as error:
            self._player.log(f"[gate] activity_shooting_game_shoot failed: {error}")

    # Answers with everything the shots ever won.
    def _on_record(self, request: Request) -> None:
        try:
            totals = state_store.get_shooting_game_rewards(self._player.account_id) if self._player.account_id else {}
            items = [{"id": item_id, "count": count} for item_id, count in totals.items()]
            self._player.reply(request, {"errcode": OK, "items": items})
        except Exception as error:
            self._player.log(f"[gate] activity_shooting_game_record failed: {error}")

    # Helpers

    # The game day, which decides when the board and the login task renew.
    @staticmethod
    def _today() -> int:
        return daily_reset.day_index(int(clock.time()))

    # Today's targets: the saved ones, or a new board (saved if logged in) on a new day.
    def _targets(self) -> list:
        today = self._today()
        saved = state_store.get_shooting_game_state(self._player.account_id) if self._player.account_id else {}
        if saved.get("targets") and saved.get("day_index") == today:
            return saved["targets"]
        targets = rules.new_targets()
        if self._player.account_id:
            state_store.set_shooting_game_targets(self._player.account_id, targets, today)
        return targets

    # Gives a task's items and adds them to `totals` ({item id: count}).
    def _give_task_items(self, task: dict, totals: dict) -> None:
        for item_id, count in task.get("items", []):
            event_tasks.add_to_account(state_store, self._player.account_id, item_id, count)
            totals[item_id] = totals.get(item_id, 0) + count

    # Takes a shot's cost. False if the player has not enough.
    def _pay(self, kind: int) -> bool:
        item_id, cost = rules.shot_cost(kind)
        have = state_store.get_res_amounts(self._player.account_id).get(item_id, 0)
        if have < cost:
            self._player.log(f"[gate] shooting_game_shoot REFUSED: insufficient item {item_id}x{cost} (has {have})")
            return False
        state_store.add_res_amount(self._player.account_id, item_id, -cost)
        return True

    # Gives the target's prizes, plus the bonus item for a random shot, and records them. Returns {item id: total}.
    def _give_prizes(self, kind: int, hit: dict) -> dict:
        prizes = list(hit.get("items", []))
        if kind == rules.RANDOM_SHOT:
            prizes.append((rules.CONFIG["byproduct_item_id"], rules.CONFIG["byproduct_item_count"]))
        totals: dict[int, int] = {}
        for item_id, count in prizes:
            event_tasks.add_to_account(state_store, self._player.account_id, item_id, count)
            totals[item_id] = totals.get(item_id, 0) + count
            state_store.add_shooting_game_reward(self._player.account_id, item_id, count)
        return totals

    # Shows the hit target. An error is only logged.
    def _push_hit(self, target: dict) -> None:
        try:
            self._player.push("gs2c_activity_shooting_game_update", {
                "activity_id": rules.CONFIG["activity_id"], "shooting_target_list": [rules.target_view(target)]})
        except Exception as error:
            self._player.log(f"[gate] push shooting_game_update failed: {error}")

    # Shows the reward window for {item id: count}, if any. A failure is only logged: the items are already given.
    def _push_awards(self, awards: dict) -> None:
        if not awards:
            return
        try:
            entries = [{"id": item_id, "count": count, "uuid": NO_BAG_ID} for item_id, count in awards.items()]
            self._player.push("gs2c_award_record", {"award_list": entries, "source_system_id": NO_SOURCE})
        except Exception as error:
            self._player.log(f"[gate] gs2c_award_record push failed: {error}")
