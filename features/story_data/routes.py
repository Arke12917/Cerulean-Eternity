# Where each kind of single stage is played: stage id -> its tower, floor, room and what the kind adds.

from features.experience_tasks import experience
import gamedata
from features.hard_mode import hardmode
from features.story_data import sidestory
from features.story_data import storychap
from features.trial_of_prophecy import trial
from core import star_conditions
from features.forsaken_eternity import rules as forsaken_rules
from features.minesweeper import rules as minesweeper_rules
from features.multiverse import rules as multiverse_rules
from features.ponder_maze import rules as ponder_rules

# The three star goals of every EX stage: (the goal's number in the game's list, its kind, its target).
# They are to clear it, to clear it within 180 seconds, and to clear it within 120 seconds.
EX_STARS = ((4, star_conditions.PASS_FLOOR, 1), (6, star_conditions.FIGHT_TIME, 180),
            (5, star_conditions.FIGHT_TIME, 120))


# One EX stage of chapters 1 to 3: its tower, floor, the room it starts in and the chapter it belongs to.
def _ex_stage(tower_id: int, floor_id: int, room_number: int, chapter_id: int) -> dict:
    return {"tower_id": tower_id, "floor_id": floor_id, "room_num": room_number, "room_id": floor_id,
            "parent_chapter_id": chapter_id,
            "star_conditions": [{"condition_id": number, "task_type": kind, "arg": [target, 0]}
                                for number, kind, target in EX_STARS]}


# The EX stages: those of chapters 1 to 3, then those of the later chapters.
EX = {10010113: _ex_stage(100103, 100106, 2, 20011),
      10020111: _ex_stage(100201, 100206, 1, 20021),
      10030111: _ex_stage(100301, 100306, 1, 20031),
      **storychap.ex_routes()}
# The character try-out stages, each with the character lent for it.
# The table's rows are stage -> (tower, floor, room, character), and the tower's number is also its fight number.
BUDDY_TRYOUT = {
    stage: dict(tower_id=tower, fight_id=tower, floor_id=floor, room_num=1, room_id=room, buddy_id=character)
    for stage, (tower, floor, room, character) in gamedata.table("buddy_tryout_routes").items()}
WEEKLY = multiverse_rules.routes()    # the weekly Infinite Multiverse stages
TRIAL = trial.routes()                # the Trial of Prophecy stages
# Stages that run on their own: experience, side story, hard mode, later chapters and the events' stages.
INDEPENDENT = {**experience.routes(), **sidestory.routes(), **hardmode.routes(), **storychap.routes(),
               **forsaken_rules.mobius_routes(), **ponder_rules.routes(), **minesweeper_rules.routes()}
