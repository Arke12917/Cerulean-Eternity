# Resuming a saved run at login: the game offers to continue what the server sends the progress of.

from typing import Callable, NamedTuple, Optional

import state_store
from features.story_data import storychap
from core.connection import Connection
from features.brute_force import data as brute_data
from features.story_run import resume_rules, slices
from features.story_run.history import RunHistory
from features.story_run.state import STORY_RUN, CurrentRun

# The challenge types the game has "continue?" text for; others would show an empty prompt, so they are not offered.
CONTINUE_TYPES = {STORY_RUN, 8, 9, 10}
CHAPTER_RUN = 10    # the challenge type of a chapter run saved without one


# One chapter's fixed numbers.
class ChapterRoute(NamedTuple):
    tower: int            # the tower its progress screen names
    trial_stage: int      # the stage sent for its trial characters, or 0 if none
    always_fresh: set     # stages that start over when resumed


# What resuming needs from the rest of the server.
class ResumeServices(NamedTuple):
    stage_tables: Callable[[], list]    # () -> the stage tables whose rows name a "tower_id", in the order tried
    push_progress: Callable             # (tower) sends a tower's progress


# One player's resume at login.
class RunResume:
    # `routes` holds chapter 1 to 3's fixed numbers by scope, and `next_main` chapter 1's main line.
    def __init__(self, player: Connection, run: CurrentRun, history: RunHistory, routes: dict, next_main: dict,
                 services: ResumeServices) -> None:
        self._player = player          # the connection this belongs to
        self._run = run                # the run being played, restored here
        self._history = history        # the saved chapter runs
        self._routes = routes          # each chapter's fixed numbers
        self._next_main = next_main    # chapter 1: main line stage -> the next one
        self._services = services      # the rest of the server

    # Restores whichever run was saved: a stage outside the chapters first, then a chapter run.
    def restore(self) -> None:
        self.restore_stage()
        self.restore_chapter()

    # Gives the run its last squad if it has none.
    def _restore_squad(self) -> bool:
        if self._run.team or not self._run.last_team:
            return False
        self._run.team = self._run.last_team
        return True

    # Sends a restored run's progress. An error is only logged.
    def _offer(self, tower: int, what: str) -> None:
        try:
            self._services.push_progress(tower)
            self._player.log(f"[gate] restored {what} -> pushed gs2c_tower_progress (the game offers Continue)")
        except Exception as error:
            self._player.log(f"[gate] active_run restore push failed: {error}")

    # Forgets the saved run, which cannot be resumed.
    def _drop(self, why: str) -> None:
        self._player.log(f"[gate] active_run: {why} -- dropping the stale resume pointer (chapter history kept)")
        state_store.clear_active_run(self._player.account_id)

    # Stages outside chapters 1 to 3

    # The tower of a stage, from the first stage table naming it, or None.
    def _tower_of(self, stage: int) -> Optional[int]:
        for table in self._services.stage_tables():
            row = table.get(stage)
            if row is not None:
                return row.get("tower_id")
        return None

    # The saved run of a stage outside the chapters, if it can be offered. Endless stages resume on their own.
    def _saved_stage(self) -> Optional[dict]:
        run = state_store.get_active_run(self._player.account_id)
        if not run or run.get("chapter") != "point":
            return None
        stage = run.get("point_id")
        if stage is None or stage in brute_data.STAGES:
            return None
        if (run.get("challenge_type") or STORY_RUN) not in CONTINUE_TYPES:
            self._player.log(f"[gate] active_run stage {stage}: challenge type {run.get('challenge_type')} has no "
                             "Continue text in the game -- not offered")
            return None
        return run

    # Restores a saved run of a stage outside chapters 1 to 3, including a side chapter's.
    def restore_stage(self) -> None:
        if not self._player.account_id:
            return
        run = self._saved_stage()
        if run is None:
            return
        stage = run.get("point_id")
        tower = self._tower_of(stage)
        if tower is None:
            self._drop(f"stage {stage} is in no stage table")
            return
        self._run.enter_point(stage)
        self._run.side_active = False
        if stage in storychap.CHAPTERS and not self._enter_side_chapter(stage, run.get("entry_node")):
            return
        self._run.challenge_type = run.get("challenge_type") or STORY_RUN
        if self._restore_squad():
            self._player.log(f"[gate] resume: restored the last squad "
                             f"({len((self._run.team or {}).get('buddys') or [])} characters)")
        self._offer(tower, f"stage {stage} (challenge type {self._run.challenge_type}, tower {tower})")

    # Restores a side chapter run at its saved story stage. Without a valid one the run is dropped.
    def _enter_side_chapter(self, stage: int, node: Optional[int]) -> bool:
        if node not in storychap.NODES:
            self._drop(f"side chapter run without a valid story stage ({node})")
            self._run.point_id = None
            return False
        self._run.side_active = True
        self._run.node_id = node
        self._run.trial_point_id = stage
        self._run.trial_floor = storychap.NODES[node]["floor_idx"]
        return True

    # Chapters 1 to 3

    # Restores a saved chapter run, unless a stage or endless run was already restored.
    def restore_chapter(self) -> None:
        if not self._player.account_id:
            return
        if self._run.point_id is not None or self._run.challenge_type == brute_data.RESUME_CHALLENGE_TYPE:
            return
        run = state_store.get_active_run(self._player.account_id)
        scope = run.get("chapter") if run else None
        if scope not in self._routes:
            return
        stage = self._stage_to_resume(scope, run.get("entry_node"))
        if stage is None:
            self._drop(f"{scope} has no progress and no valid stage")
            return
        self._enter_chapter(scope, stage, run.get("challenge_type") or CHAPTER_RUN)
        tag = self._history.tables.chapter(scope).nodes.get(stage, {}).get("tag")
        self._offer(self._routes[scope].tower, f"active_run: {scope} stage {stage} ({tag})")

    # The events of the current run in a chapter.
    def _current_events(self, scope: str) -> list:
        return slices.current_run(state_store.read_run_audit(self._player.account_id, scope))

    # The stage a chapter run resumes at. If chapter 2's or 3's history cannot be read, the saved stage.
    def _stage_to_resume(self, scope: str, saved: Optional[int]) -> Optional[int]:
        tables = self._history.tables
        if scope == "ch1":
            position = self._history.last_position("ch1")
            return resume_rules.chapter1(tables, saved, position, self._next_main, self._progress_in_chapter1)
        try:
            events = self._current_events(scope)
            if scope == "ch3":
                return resume_rules.chapter3(tables, saved, events)
            stage, moved_from = resume_rules.chapter2(
                tables, saved, events,
                lambda floor, number: self._history.room_progressed(events, floor, number))
            if moved_from is not None:
                self._player.log(f"[gate] ch2 resume: the last room belongs to a later stage: {moved_from} -> {stage}")
            return stage
        except Exception as error:
            self._player.log(f"[gate] {scope} resume-position derive failed: {error}")
            return saved if saved in tables.chapter(scope).nodes else None

    # Whether anything happened in a chapter 1 room during the current run.
    def _progress_in_chapter1(self, floor: int, number: int) -> bool:
        try:
            events = self._current_events("ch1")
        except Exception:
            events = []
        return self._history.room_progressed(events, floor, number)

    # Seats the heroes that the squad rule of chapter 1's stage `stage` (on the floor `floor`) fixes, as the lineup screen does for a stage started fresh.
    # A resumed squad is the one the run started with, so it lacks a hero that joined on the way, such as Ninsar in stage 1-9.
    def _seat_forced_heroes(self, stage: int, floor: Optional[int]) -> None:
        point = self._routes["ch1"].trial_stage
        if not (self._run.team and point and floor):
            return
        seated = storychap.correct_fight_team(point, storychap.stage_rule_key(point, stage, floor), self._run.team)
        if seated is not self._run.team:
            self._player.log(f"[gate] resume: the squad of stage {stage} was seated by its rule: {self._run.team} -> {seated}")
            self._run.team = seated

    # Sets the run to a chapter stage.
    def _enter_chapter(self, scope: str, stage: int, challenge_type: int) -> None:
        route = self._routes[scope]
        self._run.node_id = stage
        self._run.point_id = None
        if scope == "ch1":
            self._run.ch2_active = False
        elif scope == "ch2":
            self._run.ch2_active = True
            self._run.ch2_first_enter = True
        else:
            self._run.ch3_active = True
            self._run.ch2_active = False
        if stage in route.always_fresh:
            self._history.restart_stage(stage)
        floor = self._history.tables.chapter(scope).nodes.get(stage, {}).get("floor_idx")
        self._run.trial_point_id = route.trial_stage or None
        self._run.trial_floor = floor
        self._run.challenge_type = challenge_type
        self._restore_squad()
        if scope == "ch1":
            self._seat_forced_heroes(stage, floor)
