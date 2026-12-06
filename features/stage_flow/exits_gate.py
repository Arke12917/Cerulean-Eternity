# Leaving a stage on the game server: settling its result, quitting a chapter, and quitting without either.

from typing import Callable, NamedTuple, Optional

import state_store
from core.connection import Connection
from core.router import Request, Router
from core.results import OK
from features.brute_force import data as brute_data
from features.story_run.history import RunHistory
from features.story_run.state import CurrentRun


# What leaving a stage touches in the rest of the server.
class ExitServices(NamedTuple):
    leave_progress: Callable        # ends the run and sends the cleared screen
    push_cleared: Callable          # sends the cleared screen
    settle_minesweeper: Callable    # (settled, retrying) settles a Minesweeper battle
    settle_tome: Callable           # (stage) settles a Tome of Fate run


# One player's exits.
class StageExits:
    # `player` is the connection, `run` what it is playing and `history` the saved chapter runs.
    def __init__(self, player: Connection, run: CurrentRun, history: RunHistory, services: ExitServices) -> None:
        self._player = player        # the connection these belong to
        self._run = run              # the run being played
        self._history = history      # the saved chapter runs
        self._services = services    # the rest of the server

    # Tells `router` which messages leave stages.
    def register(self, router: Router) -> None:
        router.add("c2gs_tower_settlement", self._on_settlement)
        router.add("c2gs_chapter_quit", self._on_chapter_quit)

    # The chapter of the run being played, as (whether it is a chapter run, its scope).
    def _chapter_run(self) -> tuple[bool, str]:
        scope = "ch3" if self._run.ch3_active else "ch2" if self._run.ch2_active else "ch1"
        return self._run.point_id is None, scope

    # Shortens a chapter's saved history. An error is only logged.
    def _compact(self, scope: str) -> None:
        try:
            counts = state_store.compact_run_audit(self._player.account_id, scope)
            if counts:
                self._player.log(f"[gate] compacted {scope} audit log {counts[0]} -> {counts[1]} events")
        except Exception as error:
            self._player.log(f"[gate] audit compaction failed: {error}")

    # Forgets what a left stage saved for resuming. Chapter runs keep their rooms and history, which is shortened.
    # Other stages forget their cleared rooms; `settled` stages their endless and Tome runs too.
    def _forget(self, chapter_run: bool, scope: str, stage: Optional[int], settled: bool) -> None:
        account_id = self._player.account_id
        if not account_id:
            return
        state_store.clear_active_run(account_id)
        if chapter_run:
            self._compact(scope)
            return
        state_store.clear_cleared_rooms(account_id)
        self._player.log("[gate] cleared persisted cleared-room record (a stage was left)")
        if not settled:
            return
        if stage in brute_data.STAGES:
            state_store.clear_infinite_active_run(account_id)
            self._player.log("[gate] cleared infinite_active_run (tower_settlement)")
        state_store.clear_curse_ring_active_run(account_id)
        self._player.log("[gate] cleared curse_ring_active_run (tower_settlement)")

    # The result screen was closed, either to leave or to try the stage again.
    # A retried chapter 3 stage restarts at the stage the run reached.
    # Leaving ends the run before its kind is checked, so an endless run's save is only cleared on a retry (on the list to check).
    def _on_settlement(self, request: Request) -> None:
        again = request.body.get("is_again_challenge")
        self._player.log(f"[gate] c2gs_tower_settlement is_again_challenge={again}")
        self._player.reply(request, {"errcode": OK})
        self._services.settle_minesweeper(bool(request.body.get("minesweeper_is_settlement")), bool(again))
        chapter_run, scope = self._chapter_run()
        if again and self._run.ch3_active:
            self._run.ch3_retry_target = self._history.latest_ch3_stage()
            self._player.log(f"[gate] tower_settlement is_again (ch3) -- retry target "
                             f"node = {self._run.ch3_retry_target}")
        try:
            self._services.settle_tome(self._run.point_id)
        except Exception as error:
            self._player.log(f"[gate] CURSE_RING settle failed: {error}")
        if not again:
            self._run.end()
        self._services.push_cleared()
        self._forget(chapter_run, scope, self._run.point_id, settled=True)

    # The player quit from the stage menu. This message is answered with "err_code", not "errcode".
    def _on_chapter_quit(self, request: Request) -> None:
        self._player.reply(request, {"err_code": OK})
        self._player.log(f"[gate] c2gs_chapter_quit is_player_exit={request.body.get('is_player_exit')}")
        chapter_run, scope = self._chapter_run()
        self._run.end()
        self._services.push_cleared()
        self._forget(chapter_run, scope, None, settled=False)

    # The fight server reports a stage was left without a result: ends the run and forgets its saves.
    def drop_stage_run(self) -> None:
        stage = self._run.point_id
        self._services.leave_progress()
        account_id = self._player.account_id
        if account_id:
            state_store.clear_active_run(account_id)
            state_store.clear_cleared_rooms(account_id)
            if stage in brute_data.STAGES:
                state_store.clear_infinite_active_run(account_id)
        self._player.log(f"[gate] cleared point-run state (point_id={stage}) after quitting without settling")
