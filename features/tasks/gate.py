# Tasks on the game server: sending the task list, and claiming rewards from every system that has tasks.
# Each system hands this module its list and its claim, so a new system only has to be added where this is built.

from typing import Callable, NamedTuple

from core import awards, item_ids, task_states
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.tasks import chapter


# A system that handles its own claims completely, sending its own rewards and task updates.
class OwnClaims(NamedTuple):
    owns: Callable[[int], bool]    # whether a task id is this system's
    claim: Callable[[list], None]    # claims its ids


# A system whose rewards are paid and shown here.
class RewardClaims(NamedTuple):
    name: str                 # what the log calls it
    claim: Callable           # (task ids) -> ({item: count}, claimed ids); ids that are not its own are ignored
    shown_last: bool = False  # its reward window and tasks are sent after the others', though it is paid in turn


# What the task list needs from the rest of the server.
class TaskServices(NamedTuple):
    entry_lists: tuple      # functions each giving one system's tasks, in the order the list is sent
    own_claims: tuple       # OwnClaims, asked first and in this order
    reward_claims: tuple    # RewardClaims, in the order they are paid, which decides new bag entries' order
    push_bag: Callable      # sends the bag
    push_resources: Callable    # sends the currencies
    push_items: Callable    # sends the changed items
    push_resource: Callable     # sends one currency's new amount
    after_list: tuple = ()  # functions run after each task list is sent, for screens that count the same tasks


# One player's tasks.
class Tasks:
    # `player` is the connection; `services` is every system with tasks.
    def __init__(self, player: Connection, services: TaskServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server

    # Tells `router` which messages claim tasks, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_task_submit", self._on_submit)
        router.add("c2gs_task_submit_list", self._on_submit)

    # Sends every task and returns them; an error is logged and gives an empty list.
    def push_list(self) -> list:
        try:
            tasks = []
            for entries in self._services.entry_lists:
                tasks.extend(entries())
            self._player.push("gs2c_task_list", {"ltask": tasks})
            claimable = sum(1 for task in tasks if task["state"] == task_states.CLAIMABLE)
            self._player.log(f"[gate] pushed gs2c_task_list ({len(tasks)} tasks, {claimable} claimable)")
            for refresh in self._services.after_list:
                refresh()
            return tasks
        except Exception as error:
            self._player.log(f"[gate] push task_list failed: {error}")
            return []

    # Sends one task's new state. An error is only logged.
    def push_task(self, task: dict) -> None:
        try:
            self._player.push("gs2c_task_info", {"task": task})
            self._player.log(f"[gate] pushed gs2c_task_info id={task.get('id')} state={task.get('state')}")
        except Exception as error:
            self._player.log(f"[gate] push task_info failed: {error}")

    # After a story stage clear, sends the list and the chapter tasks it completes. An error is only logged.
    def refresh_stage(self, stage: int) -> None:
        try:
            completed = chapter.tasks_for_stage(int(stage))
            if not completed:
                return
            changed = [task for task in chapter.entries(self._player.account_id) if task["id"] in completed]
            self.push_list()
            for task in changed:
                self.push_task(task)
        except Exception as error:
            self._player.log(f"[gate] chapter progress refresh failed: {error}")

    # Claims one task or a list. Systems with their own claims go first; the rest are paid here.
    def _on_submit(self, request: Request) -> None:
        body = request.body
        if request.name == "c2gs_task_submit":
            task_ids = [body.get("id")] if body and body.get("id") else []
        else:
            task_ids = (body.get("id_list") or []) if body else []
        for system in self._services.own_claims:
            theirs = [task_id for task_id in task_ids if system.owns(task_id)]
            if theirs and self._player.account_id:
                system.claim(theirs)
                task_ids = [task_id for task_id in task_ids if task_id not in theirs]
                if not task_ids:
                    self._player.reply(request, {"errcode": OK})
                    return
        self._claim_rewards(request.name, task_ids)
        self._player.reply(request, {"errcode": OK})

    # Pays every claim, shows each system's reward window, then sends what changed and the claimed tasks.
    def _claim_rewards(self, message: str, task_ids: list) -> None:
        paid = [(system, *system.claim(task_ids)) for system in self._services.reward_claims]
        self._player.log(f"[gate] {message} ids={task_ids} "
                         + " ".join(f"{system.name}_claimed={claimed}" for system, _totals, claimed in paid))
        shown = sorted(paid, key=lambda result: result[0].shown_last)    # keeps the order apart from the flagged ones
        for system, totals, claimed in shown:
            if totals:
                awards.show(self._player, [awards.entry(item, count) for item, count in totals.items()])
                self._player.log(f"[gate] showed {system.name} task rewards for {claimed}: {totals}")
        claimed_here = [task_id for _system, _totals, claimed in shown for task_id in claimed]
        if claimed_here:
            self._services.push_bag()
            self._services.push_resources()
            items = set()    # filled in the shown order, which fixes the order the items are sent in
            for _system, totals, _claimed in shown:
                items.update(totals.keys())
            self._services.push_items(list(items))
            for item in items:
                if item <= item_ids.LAST_CURRENCY_ID:
                    self._services.push_resource(item)
        claimed_all = claimed_here
        if claimed_all:
            by_id = {task["id"]: task for task in self.push_list()}
            for task_id in claimed_all:
                if task_id in by_id:
                    self.push_task(by_id[task_id])
