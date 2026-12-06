# Achievements on the game server: the achievement screen, claims, and telling the game about progress as it happens.

from typing import Callable, NamedTuple, Optional

import clock
from core import awards
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.achievements import rules

# Seconds between full checks of every achievement, which read most of the account.
SYNC_INTERVAL = 3
# The resource stage goal's condition type (cond_material_page).
MATERIAL_ACHIEVEMENT = 1144
# The "new" mark a freshly earned title is sent with.
NEW_TITLE_STATUS = 0


# What achievements use of other features.
class AchievementServices(NamedTuple):
    lookups: rules.Lookups          # what the progress checks read outside the achievement store
    material_kinds: dict            # resource stage id -> its material kind
    grant_items: Callable           # gives reward items and shows them
    push_task: Callable             # sends one task's state
    push_business_cards: Callable   # resends the player's business cards


# One player's achievements.
class Achievements:
    # `player` is the connection; `services` is what achievements use of others.
    def __init__(self, player: Connection, services: AchievementServices) -> None:
        self._player = player        # the connection these belong to
        self._services = services    # lookups, rewards and pushes
        self._last_sync: float = 0          # when every achievement was last checked on this connection

    # Tells `router` which messages are these, so that the list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_achievement_list", self._on_list)
        router.add("c2gs_achievement_get_award", self._on_claim_milestone)
        router.add("c2gs_achievement_complete_time", self._on_done_times)

    # Progress, called by other features

    # Every achievement for the full task list, after checking for new ones.
    def task_entries(self) -> list:
        if not self._player.account_id:
            return []
        state, ctx = self._load()
        if rules.detect(state, ctx):
            rules.save(self._player.account_id, state)
        return rules.task_entries(state, ctx)

    # Something happened that these condition types count: checks everything, then sends the unfinished ones of those types.
    # A failure is only logged.
    def push_progress(self, condition_types: set) -> None:
        if not self._player.account_id:
            return
        try:
            self.resync()
            state, ctx = self._load()
            for achievement in rules.ACHS.values():
                if achievement["type"] in condition_types and str(achievement["task"]) not in state["done"]:
                    self._services.push_task(rules.task_entry(state, ctx, achievement))
        except Exception as error:
            self._player.log(f"[gate] achievement progress push failed: {error}")

    # sync() without the usual wait.
    def resync(self) -> None:
        self._last_sync = 0
        self.sync()

    # Checks every achievement and sends the new ones with their groups' milestones, at most once every few seconds.
    # A failure is only logged.
    def sync(self) -> None:
        if not self._player.account_id:
            return
        now = clock.time()
        if now - self._last_sync < SYNC_INTERVAL:
            return
        self._last_sync = now
        try:
            state, ctx = self._load()
            new = rules.detect(state, ctx)
            if not new:
                return
            rules.save(self._player.account_id, state)
            groups = set()
            for task_id in new:
                self._services.push_task(rules.task_entry(state, ctx, rules.ACH_BY_TASK[task_id]))
                groups.add(rules.ACH_BY_TASK[task_id]["group"])
            for group_id in groups:
                for milestone_id in rules.GROUPS[group_id]["progress"]:
                    if milestone_id:
                        self._push_milestone(state, milestone_id)
            self._player.log(f"[gate] achievements completed: {new}")
        except Exception as error:
            self._player.log(f"[gate] achievement sync failed: {error}")

    # A new character: sends its achievement group. A failure is only logged.
    def group_unlocked(self, character_id: int) -> None:
        try:
            for group_id, group in rules.GROUPS.items():
                if group["unlock_buddy"] == character_id:
                    state = rules.load(self._player.account_id)
                    self._player.push("gs2c_achievement_group_unlock", {"achievements": rules.group_entry(state, group_id)})
        except Exception as error:
            self._player.log(f"[gate] achievement group unlock push failed: {error}")

    # Resource stage `material_id` was cleared `times` times.
    def material_cleared(self, material_id: Optional[int], times: int) -> None:
        kind = self._services.material_kinds.get(material_id)
        if self._player.account_id and kind:
            rules.bump(self._player.account_id, "mat_%d" % kind, int(times))
            self.push_progress({MATERIAL_ACHIEVEMENT})

    # Claims

    # Claims achievement tasks named in the task screen's claim message, which belongs to the task list.
    def claim_tasks(self, task_ids: list) -> None:
        state, ctx = self._load()
        rules.detect(state, ctx)
        items, claimed = [], []
        for task_id in task_ids:
            error_number, task_items = rules.claim_task(state, task_id)
            if not error_number:
                items += task_items
                claimed.append(task_id)
        self._give(state, items)
        for task_id in claimed:
            self._services.push_task(rules.task_entry(state, ctx, rules.ACH_BY_TASK[task_id]))
        self._player.log(f"[gate] achievements claimed {claimed}: grants={items}")

    # The achievement screen: every group the player sees, after checking for new achievements.
    def _on_list(self, request: Request) -> None:
        groups = []
        if self._player.account_id:
            state, ctx = self._load()
            if rules.detect(state, ctx):
                rules.save(self._player.account_id, state)
            groups = [rules.group_entry(state, group_id) for group_id in rules.unlocked_groups(ctx)]
        self._player.reply(request, {"errcode": OK, "achievements": groups})
        self._player.log(f"[gate] answered {request.name} ({len(groups)} groups)")

    # Claims a group milestone.
    def _on_claim_milestone(self, request: Request) -> None:
        error_number, items = rules.REFUSED, []
        milestone_id = (request.body or {}).get("id")
        if self._player.account_id:
            state, _ctx = self._load()
            error_number, items = rules.claim_progress(state, milestone_id)
            if not error_number:
                self._give(state, items)
                self._push_milestone(state, milestone_id)
        self._player.reply(request, {"errcode": error_number})
        self._player.log(f"[gate] {request.name} progress={milestone_id} err={error_number} items={items}")

    # When each done achievement was reached, in task id order.
    def _on_done_times(self, request: Request) -> None:
        times = []
        if self._player.account_id:
            done = rules.load(self._player.account_id)["done"]
            times = [{"task_id": int(task_id), "finish_time": reached}
                     for task_id, reached in sorted(done.items(), key=lambda item: int(item[0]))]
        self._player.reply(request, {"errcode": OK, "achievement_complete_time": times})
        self._player.log(f"[gate] answered {request.name} ({len(times)} done)")

    # Helpers

    # The saved state and a fresh set of account data for the checks.
    def _load(self) -> tuple:
        state = rules.load(self._player.account_id)
        return state, rules.Context(self._player.account_id, self._services.lookups, state["counters"])

    # Records titles and cards, saves, gives the other items and shows the new titles and cards.
    def _give(self, state: dict, items: list) -> None:
        titles, cards = rules.grant_cosmetics(state, items)
        rules.save(self._player.account_id, state)
        self._services.grant_items(rules.grantable(items), source_system_id=awards.NO_SOURCE)
        self._push_cosmetics(titles, cards)

    # Sends one milestone's state.
    def _push_milestone(self, state: dict, milestone_id: int) -> None:
        done = rules.group_done_count(state, rules.PROGRESS[milestone_id]["group"])
        self._player.push("gs2c_achievement_info", {"achievement": rules.progress_entry(state, milestone_id, done)})

    # Shows newly earned titles and business cards. A failure is only logged.
    def _push_cosmetics(self, titles: list, cards: list) -> None:
        try:
            for title_id in titles:
                title = {"id": title_id, "create_time": int(clock.time()), "status": NEW_TITLE_STATUS}
                self._player.push("gs2c_title_info", {"title": title})
            if cards:
                self._services.push_business_cards()
        except Exception as error:
            self._player.log(f"[gate] push cosmetics failed: {error}")
