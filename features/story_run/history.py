# The saved history of chapter 1 to 3 runs: reading it, trimming it on a backtrack and finding where a run resumes.
# The project's docs/run-audit-log.md describes the events.

from typing import Optional

import state_store
from core.connection import Connection
from features.story_run import backtrack, slices
from features.story_run.state import CurrentRun
from features.story_run.tables import CHAPTER_SCOPES, HistoryTables


# One player's run history.
class RunHistory:
    # `player` is the connection, `run` what it is playing, and `tables` the story tables.
    def __init__(self, player: Connection, run: CurrentRun, tables: HistoryTables) -> None:
        self._player = player    # the connection this belongs to
        self._run = run          # the run being played
        self.tables = tables     # the story tables
        # The room id a resume skipped over, or None. The game is told it when it enters the room it resumes in.
        self.skipped_room: Optional[int] = None

    # Which kind of run a stage starts, and its floor: a chapter for chapter 1 to 3 stages, else "point".
    def chapter_of(self, stage: Optional[int]) -> tuple:
        if stage is not None:
            for scope in CHAPTER_SCOPES:
                chapter = self.tables.chapter(scope)
                if stage in chapter.nodes:
                    row = chapter.nodes[stage]
                    return scope, row["floor_id"] if scope == "ch1" else row.get("scene_map")
        return "point", None

    # The saved events of a chapter, or None without an account or if they cannot be read.
    def _events(self, scope: str) -> Optional[list]:
        if not self._player.account_id:
            return None
        try:
            return state_store.read_run_audit(self._player.account_id, scope)
        except Exception:
            return None

    # The rooms that count as cleared for the current run, or None if the history cannot tell.
    def cleared_rooms(self, scope: str) -> Optional[set]:
        events = self._events(scope)
        if events is None:
            return None
        playing = (True, self._run.node_id) if self._run.ch3_active else (False, None)
        return slices.cleared_rooms(self.tables, scope, events, playing)

    # Which doors are open for the current run, or None if the history cannot tell.
    def route_status(self, scope: str) -> Optional[dict]:
        events = self._events(scope)
        return None if events is None else slices.route_status(self.tables, scope, events)

    # The furthest chapter 1 floor a run has reached, or None. Nothing calls this (on the list of unused things).
    def furthest_ch1_floor(self) -> Optional[int]:
        if not self._player.account_id:
            return None
        order = self.tables.ch1.floors
        floors = [floor for floor in state_store.get_run_scoped_floors(self._player.account_id) if floor in order]
        return max(floors, key=order.index) if floors else None

    # The latest stage of a chapter 3 run: the last one picked, or a later one it moved on to.
    def latest_ch3_stage(self) -> Optional[int]:
        events = self._events("ch3")
        latest = None
        for event in events or []:
            if event.get("k") != "node":
                continue
            detail = event.get("p") or {}
            stage = detail.get("node_id") or event.get("n")
            if stage in self.tables.ch3.nodes and (
                    detail.get("event") == "enter" or (latest is not None and stage > latest)):
                latest = stage
        return latest

    # Whether anything was done in a room: its stage finished there, or it is saved as cleared.
    def room_progressed(self, events: list, floor: int, room: int) -> bool:
        if slices.room_finished_in(events, floor, room):
            return True
        account_id = self._player.account_id
        return bool(account_id) and (floor, room) in state_store.get_cleared_room_keys(account_id)

    # Adds the event marking that the player picked `stage` from the map.
    def _mark_pick(self, scope: str, floor: int, stage: int) -> None:
        state_store.append_run_audit(self._player.account_id, "node", floor_id=floor, room_num=None, scope=scope,
                                     node_id=stage, payload={"node_id": stage, "event": "enter"})

    # Records a stage pick as the run to resume. In chapters 1 to 3 it also backtracks to the stage.
    def record_pick(self, challenge_type: int, stage: Optional[int], point: Optional[int]) -> None:
        account_id = self._player.account_id
        if not account_id:
            return
        scope, floor = self.chapter_of(stage)
        previous = state_store.get_active_run(account_id)
        if previous is not None and scope == "point" and not (point and previous.get("point_id") == point):
            state_store.clear_cleared_rooms(account_id)    # another stage's saved rooms must not carry over
            self._player.log(f"[gate] active-run reconcile: new point stage (point={point}) differs from "
                             f"{previous} -- wiped scratch projections")
        state_store.set_active_run(account_id, challenge_type, scope, point, stage)
        if scope in CHAPTER_SCOPES and stage is not None:
            self.trim_from(scope, stage)
            try:
                self._mark_pick(scope, floor, stage)
            except Exception as error:
                self._player.log(f"[gate] challenge-episode audit append failed: {error}")

    # Backtracks to `stage`: nothing from it on counts as done.
    # Only chapter 3 deletes the events; chapters 1 and 2 keep them and leave them out when reading. An error is only logged.
    def trim_from(self, scope: str, stage: int) -> None:
        if scope not in CHAPTER_SCOPES or not self._player.account_id:
            return
        try:
            self._trim(scope, stage)
        except Exception as error:
            self._player.log(f"[gate] retry-reset audit truncation failed: {error}")

    # trim_from without the error handling.
    def _trim(self, scope: str, stage: int) -> None:
        account_id = self._player.account_id
        cutoff = backtrack.stage_order(self.tables, scope, stage)
        events = None if cutoff is None else state_store.read_run_audit(account_id, scope)
        if not events:
            return
        chests = set(state_store.get_opened_box_ids(account_id)) if scope == "ch2" else set()
        finished = state_store.get_finished_node_ids(account_id)
        trimmed = backtrack.trim(self.tables, scope, events, cutoff, finished, chests)
        if trimmed.dropped == 0:
            return
        if scope == "ch3":
            state_store.rewrite_run_audit(account_id, scope, trimmed.kept)
        forgotten = self._forget_rooms(scope, trimmed.rooms, cutoff, finished)
        if backtrack.reaches_maze(self.tables, scope, cutoff) or trimmed.rooms & set(backtrack.MAZE_ROOMS):
            for switch in backtrack.MAZE_SWITCHES:
                state_store.forget_tower_scene_var(account_id, switch)
        kept = "deleted" if scope == "ch3" else "kept in the history"
        self._player.log(f"[gate] retry reset ({scope}) to stage {stage}: {trimmed.dropped}/{len(events)} event(s) "
                         f"no longer count ({kept}); un-marked {len(forgotten)} room(s) {sorted(forgotten)}")

    # Forgets that rooms were cleared, and their switches, except a finished earlier stage's last room.
    # Returns the rooms forgotten.
    def _forget_rooms(self, scope: str, rooms: set, cutoff: int, finished: list) -> set:
        forgotten = set()
        for floor, room in rooms:
            end = backtrack.finished_end_order(self.tables, scope, floor, room, finished)
            if end is None or end >= cutoff:
                forgotten.add((floor, room))
        if forgotten:
            state_store.unmark_rooms_cleared(self._player.account_id, forgotten)
            state_store.forget_rooms_scene_vars(self._player.account_id, forgotten)
        return forgotten

    # Starts a chapter 3 stage over: backtracks to it and marks it as picked again. An error is only logged.
    def restart_stage(self, stage: int) -> None:
        if not self._player.account_id or stage not in self.tables.ch3.nodes:
            return
        try:
            self.trim_from("ch3", stage)
            self._mark_pick("ch3", self.tables.ch3.nodes[stage].get("scene_map"), stage)
            self._player.log(f"[gate] ch3 node {stage} is always-fresh-on-resume (scripted CHANGE_APPOINT_CHAR) -- "
                             "truncated its audit rows + re-opened the run marker; boss room starts fresh")
        except Exception as error:
            self._player.log(f"[gate] _ch3_force_fresh_node_audit({stage}) failed: {error}")

    # The room a resumed chapter run stands in, as (floor, room number): the last one entered in the current run.
    # In chapters 1 and 2 it skips rooms a run must not resume into, but never back into an earlier stage.
    def last_position(self, scope: str) -> Optional[tuple]:
        events = self._events(scope)
        if events is None:
            return None
        events = slices.current_run(events)
        chapter = self.tables.chapter(scope)
        skipped, skipped_stage = None, None    # the first room skipped, and its stage
        for event in reversed(events):
            floor, room = event.get("f"), event.get("r")
            if event.get("k") != "enter_room" or floor not in chapter.floors or room not in chapter.rooms.get(floor, {}):
                continue
            if skipped_stage is not None and event.get("n") != skipped_stage:
                self._player.log(f"[gate] resume position ({scope}): room ({floor}, {room}) belongs to stage "
                                 f"{event.get('n')}, not the skipped room's stage {skipped_stage} -- using the "
                                 "stage's usual entrance")
                return None
            room_id = chapter.room_id(floor, room)
            if self._skip(scope, events, floor, room, room_id):
                if skipped is None:
                    skipped, skipped_stage = room_id, event.get("n")
                continue
            if scope != "ch3":    # chapter 3 skips nothing and leaves the skipped room as it was
                self.skipped_room = skipped
            return floor, room
        return None

    # Whether a resume must not use this room. A skipped early-finish room also stops counting as cleared.
    def _skip(self, scope: str, events: list, floor: int, room: int, room_id: int) -> bool:
        chapter = self.tables.chapter(scope)
        if room_id in chapter.continue_rooms and not self.room_progressed(events, floor, room):
            self._player.log(f"[gate] resume position ({scope}): skipping room {room_id}, where only its entrance "
                             "was saved and it has its own continue event")
            return True
        if scope == "ch2" and room_id in self.tables.early_finish_rooms \
                and not slices.room_finished_in(events, floor, room):
            state_store.unmark_rooms_cleared(self._player.account_id, {(floor, room)})
            self._player.log(f"[gate] resume position ({scope}): skipping room {room_id}, cleared before its stage "
                             "finished; it no longer counts as cleared")
            return True
        return False
