# Hard mode on the game server: what clearing one of its stages does. Its stars are saved by features/hard_mode/hardmode.py.

from typing import Callable, NamedTuple

from features.hard_mode import hardmode
from core import awards, star_conditions
from core.connection import Connection
from core.stage_result import StageResult

FIRST_CLEARS = {1024}    # the achievement condition counting cleared stages


# What a hard mode clear touches in the rest of the server.
class HardModeServices(NamedTuple):
    grant_items: Callable          # gives rewards
    push_achievements: Callable    # re-sends achievements of the given conditions
    push_progress: Callable        # (tower, ...result fields) sends the tower's progress, the result screen
    push_chapter_list: Callable    # re-sends the chapter list, which shows the stars


# One player's hard mode.
class HardMode:
    # `player` is the connection; `services` reaches what a clear touches.
    def __init__(self, player: Connection, services: HardModeServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server
        self.last_awards: list = []        # the last clear's rewards, shown on its result screen

    # Records a cleared stage's stars, gives the rewards of new ones and sends the result. `info` is its route row.
    def stage_cleared(self, stage: int, info: dict, result: StageResult) -> None:
        self.last_awards = []
        stars = star_conditions.mask(info["star_conditions"], result)
        saved = hardmode.load(self._player.account_id)
        outcome = hardmode.record_result(saved, stage, stars)
        hardmode.save(self._player.account_id, saved)
        self._services.push_achievements(FIRST_CLEARS)
        if outcome["rewards"]:
            rewards = awards.merged(outcome["rewards"])
            self._services.grant_items(rewards, popup=False)
            self.last_awards = [awards.entry(item, count) for item, count in rewards]
        try:
            self._services.push_progress(
                info["tower_id"], point_win_result=True, elapsed_time=result.elapsed_seconds,
                damage_record=result.damage_record, died_hero_count=result.died_hero_count,
                blow_count=result.blow_count, condition_progress=result.condition_progress)
        except Exception as error:
            self._player.log(f"[gate] HARDMODE result tower_progress push failed: {error}")
        self._services.push_chapter_list()
        self._player.log(f"[gate] HARDMODE cleared: point={stage} star_mask={stars:03b} (new goals "
                         f"{outcome['new_bits']}, rewards {outcome['rewards']}) elapsed={result.elapsed_seconds}")
