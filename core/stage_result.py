# What the battle server reports about a won stage, as the game server passes it on.

from typing import NamedTuple, Optional


# One finished battle.
class StageResult(NamedTuple):
    elapsed_seconds: Optional[int]          # how long it took, for star goals and records
    damage_record: Optional[list]           # damage per character, shown on the result screen
    died_hero_count: int                    # characters that fell, for star goals
    blow_count: int                         # times the player was hit, for star goals
    condition_progress: Optional[dict]      # progress of the stage's other star goals, by goal
