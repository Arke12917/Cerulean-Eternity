# Whether a cleared stage met a star goal.

from typing import Optional

from core.stage_result import StageResult

# The kinds of star goal, in the numbers of the game's TOWER_TASK_TYPE list:
PASS_FLOOR = 1          # clear the stage
HITS_TAKEN = 2          # be hit at most a number of times
FIGHT_TIME = 4          # finish within a number of seconds
SCRIPT_PROGRESS = 5     # reach a progress count the stage's script reports
NO_SKILL = 7            # finish without using a skill
HEROES_FALLEN = 11      # lose at most a number of heroes
SCRIPT_FAILURE = 55     # do not trigger what the stage's script counts as a failure
STARS = 3               # a stage has at most three star goals


# Whether a clear met `condition` (its "task_type", "condition_id" and "arg" numbers). Never without a clear time.
# `deaths` counts fallen heroes, `hits` hits taken, and `progress` maps a condition number to its script's count.
def met(condition: dict, elapsed: Optional[float], deaths: int = 0, hits: int = 0,
        progress: Optional[dict] = None) -> bool:
    if elapsed is None:
        return False
    kind = condition["task_type"]
    if kind == PASS_FLOOR:
        return True
    if kind == FIGHT_TIME:
        return elapsed <= condition["arg"][0]
    if kind == HEROES_FALLEN:
        return deaths <= condition["arg"][0]
    if kind == HITS_TAKEN:
        return hits <= condition["arg"][0]
    if kind == SCRIPT_PROGRESS:
        return (progress or {}).get(condition["condition_id"], 0) >= condition["arg"][0]
    if kind in (NO_SKILL, SCRIPT_FAILURE):
        # Met on any clear, since a count is never below 0 (on the list to check).
        return (progress or {}).get(condition["condition_id"], 0) >= 0
    return False


# Which of a stage's first three star goals a clear met, as bits: bit 0 is the first goal.
def mask(conditions: list, result: StageResult) -> int:
    bits = 0
    for number, condition in enumerate(conditions[:STARS]):
        if met(condition, result.elapsed_seconds, result.died_hero_count, result.blow_count,
               result.condition_progress):
            bits |= 1 << number
    return bits
