# Results of character try-out stages and of stages that run on their own, as the fight server reports them.

from typing import Callable, NamedTuple, Optional

import state_store
from core.connection import Connection
from core.stage_result import StageResult
from features.story_run.state import CurrentRun


# What a result needs from the rest of the game server. Each feature is looked up when a result arrives.
class ResultServices(NamedTuple):
    tryout_stages: dict                      # character try-out stage id -> its route
    own_stages: dict                         # id of a stage that runs on its own -> its route and kind
    push_progress: Callable[..., None]       # sends the stage progress and result screen
    outfit_trial: Callable[[int], None]      # the Outfit Trial counts a passed stage
    character_trial: Callable[[int], None]   # the Character Trial counts a passed stage
    forsaken: Callable[..., None]            # a Forsaken Eternity stage was cleared
    hard_mode: Callable[..., None]           # a hard mode stage was cleared
    ponder: Callable[..., None]              # a Time and Thoughts battle was won
    minesweeper: Callable[..., None]         # a Petteia's Deduction battle ended in a win
    record_experience: Callable[[int], list]    # counts a pass for the Quest tab tasks; returns the tasks advanced
    push_experience_task: Callable[[int], None]    # sends one Quest tab task


# One player's single stage results.
class StageResults:
    # `player` is the connection, `run` what it is playing and `services` what a result needs.
    def __init__(self, player: Connection, run: CurrentRun, services: ResultServices) -> None:
        self._player = player        # the connection this belongs to
        self._run = run              # the stage being played
        self._services = services    # what a result needs

    # A character try-out was passed. The result screen is only sent for the stage being played, with its time.
    def tryout_passed(self, stage: int, elapsed_seconds: Optional[float] = None, damage_record: Optional[list] = None) -> None:
        services = self._services
        if self._player.account_id:
            state_store.mark_episode_passed(self._player.account_id, stage)
        services.outfit_trial(stage)
        services.character_trial(stage)
        if stage == self._run.point_id and stage in services.tryout_stages and elapsed_seconds is not None:
            services.push_progress(services.tryout_stages[stage]["tower_id"], elapsed_time=elapsed_seconds,
                                   damage_record=damage_record, point_win_result=True)
            self._player.log(f"[gate] pushed gs2c_tower_progress BUDDY_TRYOUT result point_id={stage} "
                             f"elapsed_time={elapsed_seconds:.1f}")
        self._player.log(f"[gate] BUDDY_TRYOUT episode passed: point={stage}")

    # A stage that runs on its own ended. A win goes to the feature the stage belongs to.
    # Other stages count for the Quest tab tasks and get the usual result screen.
    def own_stage_ended(self, stage: int, win: bool, elapsed_seconds: Optional[float] = None, damage_record: Optional[list] = None,
                        died_hero_count: int = 0, blow_count: int = 0, condition_progress: Optional[dict] = None) -> None:
        services = self._services
        route = services.own_stages.get(stage)
        if not route or not self._player.account_id:
            return
        if not win:
            self._player.log(f"[gate] INDEPENDENT point={stage} lost")
            return
        result = StageResult(elapsed_seconds, damage_record, died_hero_count, blow_count, condition_progress)
        if route.get("mobius_id"):
            services.forsaken(stage, route, result)
        elif route.get("hardmode"):
            services.hard_mode(stage, route, result)
        elif route.get("ponder_battle"):
            services.ponder(stage, route, result)
        elif route.get("minesweeper_battle"):
            services.minesweeper(stage, route, elapsed_seconds, damage_record, died_hero_count, blow_count,
                                 condition_progress)
        else:
            self._experience_passed(stage, route, result)

    # The result of any other stage: its Quest tab tasks and the result screen, whose error is only logged.
    def _experience_passed(self, stage: int, route: dict, result: StageResult) -> None:
        changed = self._services.record_experience(stage)
        try:
            self._services.push_progress(route["tower_id"], point_win_result=True,
                                         elapsed_time=result.elapsed_seconds, damage_record=result.damage_record,
                                         died_hero_count=result.died_hero_count)
        except Exception as error:
            self._player.log(f"[gate] INDEPENDENT result tower_progress push failed: {error}")
        for task in changed:
            self._services.push_experience_task(task)
        self._player.log(f"[gate] INDEPENDENT cleared: point={stage} (tasks advanced {changed}) "
                         f"elapsed={result.elapsed_seconds}")
