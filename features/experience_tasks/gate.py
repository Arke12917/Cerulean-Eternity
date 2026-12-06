# The experience tasks on the game server: sending them and claiming their rewards.

from typing import Callable

from features.experience_tasks import experience
from core import awards, results
from core.connection import Connection
from core.router import Request, Router


# One player's experience tasks.
class ExperienceTasks:
    # `player` is the connection; `grant_items` gives rewards.
    def __init__(self, player: Connection, grant_items: Callable) -> None:
        self._player = player              # the connection these belong to
        self._grant_items = grant_items    # gives task rewards

    # Tells `router` which messages are the experience tasks'.
    def register(self, router: Router) -> None:
        router.add("c2gs_get_event_reward", self._on_claim)

    # Sends every unlocked task that is not claimed yet. An error is only logged.
    def push_list(self) -> None:
        if not self._player.account_id:
            return
        try:
            rows = experience.entries(experience.load(self._player.account_id))
            # The game's message name has this spelling; the other two lists in it are never filled.
            self._player.push("gs2c_chain_cenre_event_data",
                              {"event_list": rows, "buddy_event": [], "mascot_event": []})
            claimable = sum(1 for row in rows if row["state"] == experience.COMPLETE)
            self._player.log(f"[gate] pushed gs2c_chain_cenre_event_data ({len(rows)} task(s), "
                             f"{claimable} claimable)")
        except Exception as error:
            self._player.log(f"[gate] push chain_cenre_event_data failed: {error}")

    # Sends one task. `claimed` shows it as claimed even before the save is read back. An error is only logged.
    def push_task(self, task: int, claimed: bool = False) -> None:
        try:
            row = experience.entry(experience.load(self._player.account_id), experience.TASKS[int(task)])
            if claimed:
                row["state"] = experience.GOT_AWARD
            self._player.push("gs2c_update_event_data", {"event_data": row})
        except Exception as error:
            self._player.log(f"[gate] push update_event_data failed: {error}")

    # Records a cleared stage. Returns the unlocked tasks it counts for.
    def record_pass(self, stage: int) -> list:
        saved = experience.load(self._player.account_id)
        changed = experience.record_pass(saved, stage)
        experience.save(self._player.account_id, saved)
        return changed

    # Claims the task's reward if it is unlocked and complete.
    def _claim(self, task: int) -> tuple[int, list]:
        if not self._player.account_id:
            return results.REFUSED, []
        saved = experience.load(self._player.account_id)
        error, items = experience.claim(saved, task)
        if error == results.OK:
            experience.save(self._player.account_id, saved)
        return error, items

    # Answers a reward claim.
    def _on_claim(self, request: Request) -> None:
        task = (request.body or {}).get("task_id")
        error, items = self._claim(int(task or 0))
        if error == results.OK:
            self._grant_items(items, source_system_id=awards.NO_SOURCE)
            self.push_task(task, claimed=True)
        self._player.log(f"[gate] c2gs_get_event_reward task={task} -> err={error} items={items}")
        self._player.reply(request, {"errcode": error})
