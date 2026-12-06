# The Tome of Fate Course, weekly tasks and album on the game server: their screens, tasks and claims.

from typing import Callable, NamedTuple

import state_store
from core.connection import Connection
from features.tome_of_fate import course
from features.tome_of_fate import course_data as data


# What the Course needs from the rest of the server.
class CourseServices(NamedTuple):
    seer_level: Callable           # () -> the player's Seer level, which opens Course nodes
    push_task_list: Callable       # sends every task and returns them
    push_task: Callable            # shows one task
    push_achievements: Callable    # re-sends achievements of the given conditions


# One player's Course, weekly tasks and album.
class TomeCourse:
    # `player` is the connection; `services` reaches the level, task and achievement code.
    def __init__(self, player: Connection, services: CourseServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server

    # Tasks for the task list

    # The Course nodes as tasks.
    def course_task_entries(self) -> list:
        account_id = self._player.account_id
        return course.course_entries(account_id, self._services.seer_level()) if data.NODES and account_id else []

    # The weekly tasks, after starting a new week if one began.
    def weekly_task_entries(self) -> list:
        if not data.WEEKLY_TASKS or not self._player.account_id:
            return []
        self._reset_week()
        return course.weekly_entries(self._player.account_id)

    # The album tasks.
    def album_task_entries(self) -> list:
        account_id = self._player.account_id
        return course.album_entries(account_id) if data.ALBUM_TASKS and account_id else []

    # Claims

    # Claims Course nodes, then re-sends the Course screen if any were claimed.
    def claim_nodes(self, task_ids: list) -> tuple[dict, list]:
        if not self._player.account_id or not data.NODES:
            return {}, []
        totals, claimed = course.claim_nodes(self._player.account_id, task_ids, self._services.seer_level)
        if claimed:
            self.push_chapters()
        return totals, claimed

    # Claims weekly tasks, then album tasks; their rewards share one reward window.
    def claim_weekly_and_album(self, task_ids: list) -> tuple[dict, list]:
        account_id = self._player.account_id
        if not account_id:
            return {}, []
        totals, claimed = {}, []
        if data.WEEKLY_TASKS:
            self._reset_week()
            totals, claimed = course.claim_weekly(account_id, task_ids)
        if data.ALBUM_TASKS:
            album_totals, album_claimed = course.claim_album(account_id, task_ids)
            for item, count in album_totals.items():
                totals[item] = totals.get(item, 0) + count
            claimed += album_claimed
        return totals, claimed

    # Events from play

    # Counts an action towards this week's tasks and shows those tasks. A failed update is only logged.
    def count_week(self, kind: str, amount: int = 1) -> None:
        if not self._player.account_id or not data.WEEKLY_TASKS:
            return
        self._reset_week()
        count = state_store.increment_curse_week_progress(self._player.account_id, kind, amount)
        try:
            self._show_tasks([task_id for task_id, task in data.WEEKLY_TASKS.items() if task["kind"] == kind])
            self._player.log(f"[gate] CURSE_RING week progress: kind={kind} count={count}")
        except Exception as error:
            self._player.log(f"[gate] weekly task update failed: {error}")

    # Adds a new album entry, then updates the album, achievements and album tasks.
    def unlock_album_entry(self, section: int, entry_id: int) -> None:
        if not self._player.account_id:
            return
        if not state_store.add_curse_illustrated(self._player.account_id, section, entry_id):
            return
        self._player.push("gs2c_activity_curse_illustrated_update",
                          {"illustrated": {"type": int(section), "id_list": [int(entry_id)]}})
        self._services.push_achievements(data.ALBUM_ACHIEVEMENTS)
        self._player.log(f"[gate] CURSE_RING compendium: type {section} id {entry_id} unlocked")
        try:
            self._show_tasks([task_id for task_id, task in data.ALBUM_TASKS.items() if task["type"] == int(section)])
        except Exception as error:
            self._player.log(f"[gate] compendium task refresh failed: {error}")

    # Pushes

    # Sends the open Course chapters. An error is only logged.
    def push_chapters(self) -> None:
        if not self._player.account_id:
            return
        try:
            listed = course.chapters(self._player.account_id) if data.NODES else []
            self._player.push("gs2c_activity_curse_chapter_list", {"curse_chapter_list": listed})
            self._player.log(f"[gate] pushed gs2c_activity_curse_chapter_list ({len(listed)} chapters)")
        except Exception as error:
            self._player.log(f"[gate] push curse_chapter_list failed: {error}")

    # Sends the album. An error is only logged.
    def push_album(self) -> None:
        if not self._player.account_id:
            return
        try:
            sections = course.album(self._player.account_id)
            self._player.push("gs2c_activity_curse_illustrated_list", {"illustrateds": sections})
            self._player.log(f"[gate] pushed gs2c_activity_curse_illustrated_list ({len(sections)} categories)")
        except Exception as error:
            self._player.log(f"[gate] push curse_illustrated_list failed: {error}")

    # Sends the task list, then each of these tasks that is on it.
    def _show_tasks(self, task_ids: list) -> None:
        by_id = {task["id"]: task for task in self._services.push_task_list()}
        for task_id in task_ids:
            if task_id in by_id:
                self._services.push_task(by_id[task_id])

    # Starts a new week of weekly tasks if one began.
    def _reset_week(self) -> None:
        week = course.reset_week(self._player.account_id)
        if week is not None:
            self._player.log(f"[gate] CURSE_RING weekly tasks reset for week {week}")
