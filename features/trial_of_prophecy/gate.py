# The Trial of Prophecy on the game server: its stage list and clears.
# Its stages and stars are in features/trial_of_prophecy/trial.py.

from typing import Callable, NamedTuple, Optional

from features.trial_of_prophecy import trial
from core import awards, results, star_conditions
from core.connection import Connection
from core.router import Request, Router
from core.stage_result import StageResult

# Stage -> its tower, floor, room, star goals and star rewards.
ROUTES = trial.routes()


# What the trial needs from the rest of the server.
class TrialServices(NamedTuple):
    episode_passed: Callable    # (stage) -> whether a stage outside the trial has been passed, for its opening
    grant_items: Callable       # gives rewards
    push_progress: Callable     # (tower, ...result fields) sends the tower's progress, the result screen
    push_journeys: Callable     # re-sends the journey events, which trial stars open


# One player's Trial of Prophecy.
class TrialOfProphecy:
    # `player` is the connection; `services` reaches what the trial touches.
    def __init__(self, player: Connection, services: TrialServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server
        self.last_awards: list = []        # the last clear's rewards, shown on its result screen

    # Tells `router` which messages are the trial's.
    def register(self, router: Router) -> None:
        router.add("c2gs_climbing_tower_gain_star_award", self._on_note)
        router.add("c2gs_climbing_tower_remove_tip", self._on_note)

    # Sends every stage with its stars and whether it is open. An error is only logged.
    def push_list(self) -> None:
        if not self._player.account_id:
            return
        try:
            rows = trial.entries(trial.load(self._player.account_id), self._services.episode_passed)
            self._player.push("gs2c_climbing_tower_list", {"climbing_towers": rows, "finish_star_ids": []})
            opened = [row["id"] for row in rows if row["condition_open"] and row["front_open"]]
            stars = {row["id"]: row["star"] for row in rows if row["star"]}
            self._player.log(f"[gate] pushed gs2c_climbing_tower_list (open={opened}, stars={stars})")
        except Exception as error:
            self._player.log(f"[gate] push climbing_tower_list failed: {error}")

    # Sends one stage, by its trial number. `saved` is the saved progress, if the caller has it. Errors are logged.
    def _push_stage(self, number: int, saved: Optional[dict] = None) -> None:
        try:
            saved = saved or trial.load(self._player.account_id)
            row = trial.entry(saved, number, self._services.episode_passed)
            self._player.push("gs2c_climbing_tower_update", {"climbing_tower": row})
        except Exception as error:
            self._player.log(f"[gate] push climbing_tower_update failed: {error}")

    # The fight server reports the end of a trial stage. A win records stars and gives the rewards of new ones.
    def finish(self, stage: int, win: bool, result: Optional[StageResult] = None) -> None:
        info = ROUTES.get(stage)
        if not info or not self._player.account_id:
            return
        self.last_awards = []
        if not win:
            self._player.log(f"[gate] TRIAL point={stage} lost")
            return
        stars = star_conditions.mask(info["star_conditions"], result)
        saved = trial.load(self._player.account_id)
        outcome = trial.record_result(saved, stage, stars)
        trial.save(self._player.account_id, saved)
        if outcome["rewards"]:
            rewards = awards.merged(outcome["rewards"])
            self._services.grant_items(rewards, popup=False)
            self.last_awards = [awards.entry(item, count) for item, count in rewards]
        self._push_result(info["tower_id"], result)
        for number in outcome["changed"]:
            self._push_stage(number, saved)
        self._services.push_journeys()
        self._player.log(f"[gate] TRIAL cleared: point={stage} star_mask={stars:03b} (new goals "
                         f"{outcome['new_bits']}, rewards {outcome['rewards']}) elapsed={result.elapsed_seconds}")

    # Sends the result screen. An error is only logged.
    def _push_result(self, tower: int, result: StageResult) -> None:
        try:
            self._services.push_progress(
                tower, point_win_result=True, elapsed_time=result.elapsed_seconds,
                damage_record=result.damage_record, died_hero_count=result.died_hero_count,
                blow_count=result.blow_count, condition_progress=result.condition_progress)
        except Exception as error:
            self._player.log(f"[gate] TRIAL result tower_progress push failed: {error}")

    # Answers the star reward and new-mark messages with success and keeps nothing (on the list to check).
    def _on_note(self, request: Request) -> None:
        self._player.log(f"[gate] {request.name} {request.body}")
        self._player.reply(request, {"errcode": results.OK})
