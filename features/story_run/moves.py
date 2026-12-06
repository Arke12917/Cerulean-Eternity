# Moves a chapter 1 or 2 run on to a later stage, when the fight server sees the player reach it.

from typing import Callable

import state_store
from core.connection import Connection
from features.story_run.history import RunHistory
from features.story_run.state import CurrentRun


# One player's moves between story stages during a fight.
class StageMoves:
    # `player` is the connection, `run` what it is playing and `history` the run history.
    # `routes` gives each chapter's tower, and `push_progress` sends the stage progress screen.
    def __init__(self, player: Connection, run: CurrentRun, history: RunHistory, routes: dict,
                 push_progress: Callable[[int], None]) -> None:
        self._player = player                  # the connection this belongs to
        self._run = run                        # the run being played
        self._history = history                # the run history, whose tables list the stages
        self._routes = routes                  # chapter -> its route (resume.ChapterRoute)
        self._push_progress = push_progress    # sends a tower's progress screen

    # Makes `stage` the current one: records it in the run history and sends the chapter's progress screen.
    # `scope` is "ch2" for chapter 2; anything else is chapter 1. Stages the chapter does not have are ignored.
    def move_to(self, stage: int, scope: str = "ch1") -> None:
        chapter_name = "ch2" if scope == "ch2" else "ch1"
        chapter = self._history.tables.chapter(chapter_name)
        if stage not in chapter.nodes:
            return
        self._run.node_id = stage
        if chapter_name == "ch2":
            self._run.ch2_active = True
        self._record(chapter_name, chapter, stage)
        self._push_progress(self._routes[chapter_name].tower)
        self._player.log(f"[gate] applied direct {chapter_name} node transition -> "
                         f"current_node_id={self._run.node_id}, re-pushed gs2c_tower_progress")

    # Adds the move to the chapter's run history. An error is only logged.
    def _record(self, chapter_name: str, chapter, stage: int) -> None:
        if not self._player.account_id:
            return
        try:
            state_store.append_run_audit(self._player.account_id, "node",
                                         floor_id=chapter.nodes[stage][chapter.floor_key], room_num=None,
                                         scope=chapter_name, node_id=stage,
                                         payload={"node_id": stage, "event": "transition"})
        except Exception as error:
            self._player.log(f"[gate] {chapter_name} node-transition audit append failed: {error}")
