# The chapter map on the game server: sending the chapter list and the story stage list.

from typing import NamedTuple, Optional

from features.hard_mode import hardmode
import state_store
from features.story_data import storychap
from core.connection import Connection
from features.chapter_lists import rules, unlock
from features.seer_level import seer
from features.head_librarian import data as librarian_data


# The story tables the lists are built from.
class ChapterTables(NamedTuple):
    ex_stages: dict                # EX stage -> its tower, floor, room, chapter and star goals
    next_main: dict                # chapter 1: main line stage -> the next one
    gap_after: dict                # chapter 1: main line stage -> the story-only stages that follow it
    second: rules.StoryStages      # chapter 2
    third: rules.StoryStages       # chapter 3


# One player's chapter map.
class ChapterLists:
    # `player` is the connection; `tables` are the story tables.
    def __init__(self, player: Connection, tables: ChapterTables) -> None:
        self._player = player    # the connection this belongs to
        self._tables = tables    # the story tables

    # How many stars an EX stage's best time has earned, or None for another kind of stage.
    def ex_star_count(self, stage: int) -> Optional[int]:
        return rules.ex_star_count(self._player.account_id, stage, self._tables.ex_stages)

    # When a stage of a kind is cleared mid-session, the chapter list is sent again.
    def refresh(self) -> None:
        self.push_chapters()
        self._player.log("[gate] pushed gs2c_chapter_list refresh (direct in-process push)")

    # An EX or side chapter stage's best clear time, or None.
    def _best_time(self, stage: int) -> Optional[float]:
        account_id = self._player.account_id
        return state_store.get_ex_point_best_time(account_id, stage) if account_id else None

    # The finished story stages.
    def _finished(self) -> list:
        account_id = self._player.account_id
        return state_store.get_finished_node_ids(account_id) if account_id else []

    # What the account has done that a chapter's unlock conditions ask about; `finished` are its finished story stages.
    def _progress(self, finished: set) -> unlock.Progress:
        account_id = self._player.account_id
        if not account_id:
            return unlock.Progress(lambda stage: False, 1, finished)
        passed = set(state_store.get_episodes_passed(account_id))
        return unlock.Progress(lambda stage: stage in passed or self._best_time(stage) is not None,
                               int(seer.load(account_id)["lv"]), finished)

    # Sends the chapters the account has unlocked: chapters 1 to 3 with their EX chapters, the side chapters and hard mode.
    # A main line chapter is only listed once its unlock conditions hold, because the game opens the highest main line chapter of the list as the player's current one.
    # An error is only logged.
    def push_chapters(self) -> None:
        try:
            tables = self._tables
            finished = set(self._finished())
            last_stage = max(tables.third.nodes) if tables.third.nodes else None
            loaded = (bool(tables.second.nodes), bool(tables.third.nodes))
            chapters = rules.main_chapters(self._best_time, tables.ex_stages, loaded, last_stage, finished)
            chapters.extend(storychap.chapter_entries(finished))
            chapters.extend(storychap.ex_entries(self._best_time))
            chapters = unlock.unlocked_chapters(chapters, unlock.CONDITIONS, self._progress(finished))
            if self._player.account_id:
                chapters.extend(hardmode.entries(hardmode.load(self._player.account_id)))
            self._player.push("gs2c_chapter_list", {"chapter_list": chapters})
            self._player.log(f"[gate] pushed gs2c_chapter_list ({len(chapters)} chapters)")
        except Exception as error:
            self._player.log(f"[gate] push chapter_list failed: {error}")

    # The story stage list: every listed stage and its state, and the highest listed stage.
    def _node_list(self, finished: list) -> tuple[list, int]:
        tables = self._tables
        nodes = rules.first_chapter_nodes(finished, tables.next_main, tables.gap_after)
        added = []    # stages listed beyond chapter 1's
        if librarian_data.UNLOCK_ALL_GROUPS:
            added += rules.add_finished(nodes, sorted(set(librarian_data.GROUP_OPENING_STAGES.values())))
        for chapter in (tables.second, tables.third):
            if chapter.nodes:
                added += rules.add_chapter_nodes(nodes, finished, chapter)
        added += rules.add_side_nodes(nodes, set(finished))
        highest = max(finished) if finished else 0
        return nodes, max(highest, *added) if added else highest

    # Sends the story stage list. An error is only logged.
    def push_nodes(self) -> None:
        try:
            finished = state_store.get_finished_node_ids(self._player.account_id)
            nodes, highest = self._node_list(finished)
            self._player.push("gs2c_chapter_node_list", {"nodes": nodes, "max_node_id": highest})
            self._player.log(f"[gate] pushed gs2c_chapter_node_list ({len(nodes)} nodes, finished={finished})")
        except Exception as error:
            self._player.log(f"[gate] push chapter_node_list failed: {error}")

    # Sends the treasure chests already opened, which the chapter map counts. An error is only logged.
    def push_opened_boxes(self) -> None:
        try:
            opened = state_store.get_opened_box_ids(self._player.account_id)
            self._player.push("gs2c_episode_box_list", {"box_list": opened})
            self._player.log(f"[gate] pushed gs2c_episode_box_list ({len(opened)} opened chests)")
        except Exception as error:
            self._player.log(f"[gate] push episode_box_list failed: {error}")
