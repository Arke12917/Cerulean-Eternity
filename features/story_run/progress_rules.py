# What the tower progress screen shows, which is also the result screen after a fight.

from typing import NamedTuple, Optional

from features.story_data import storychap
from core import star_conditions
from features.story_run.state import CurrentRun
from features.story_run.tables import HistoryTables

# The kinds of stage outside chapters 1 to 3. A stage may be of more than one, as side chapters are.
EX, MATERIAL, ENDLESS, TUTORIAL, BOSS = "ex", "material", "endless", "tutorial", "boss"
LIBRARIAN, WEEKLY, TRIAL, INDEPENDENT, TRYOUT = "librarian", "weekly", "trial", "independent", "tryout"    # more kinds
STELLAR, TOME = "stellar", "tome"    # Stellar Resonance and the Tome of Fate
# The kinds whose result screen shows the clear time and damage. A Tome quick clear does too.
TIMED_KINDS = {MATERIAL, BOSS, LIBRARIAN, TRYOUT, WEEKLY, TRIAL, INDEPENDENT, STELLAR}
# The kinds whose screen shows the squad.
SQUAD_KINDS = TIMED_KINDS | {ENDLESS, TUTORIAL, TOME}


# The episode and chapter numbers the screen names for chapters 1, 2 and 3.
class ChapterNumbers(NamedTuple):
    episodes: dict    # "ch1" to "ch3" -> the episode number sent
    chapters: dict    # "ch1" to "ch3" -> the chapter number sent


# The run as the progress screen sees it.
class RunView(NamedTuple):
    kinds: frozenset                  # the kinds of the stage being played, if it is not a chapter stage
    is_stage: bool                    # a stage outside chapters 1 to 3, including the new player intro
    chapter: str                      # "ch2" or "ch3" while one is played, else "ch1"
    side: Optional[dict]              # the side chapter story stage being played, or None
    ch1_row: Optional[dict]           # the chapter 1 stage's row, when a chapter 1 stage is played
    node: int                         # the story stage sent, or 0
    point: Optional[int]              # the stage being played, if it is not a chapter stage
    row: dict                         # that stage's row, which names its star goals


# The kinds of a stage, from (kind, stage table) pairs.
def kinds_of(stage: Optional[int], stage_tables: list) -> frozenset:
    return frozenset(kind for kind, table in stage_tables if stage in table)


# The run's view, or None if nothing is being played. `intro` is the new player intro's (stage, row).
def view(run: CurrentRun, stage_tables: list, tables: HistoryTables, intro: tuple) -> Optional[RunView]:
    kinds = kinds_of(run.point_id, stage_tables)
    intro_stage, intro_row = intro
    is_stage = bool(kinds) or run.point_id == intro_stage
    if not run.ch2_active and not run.ch3_active and not is_stage and run.node_id is None:
        return None
    side = storychap.NODES[run.node_id] if run.side_active and run.node_id in storychap.NODES else None
    chapter = "ch2" if run.ch2_active else "ch3" if run.ch3_active else "ch1"
    ch1_row, node = None, 0
    if chapter != "ch1" or side is not None:
        node = run.node_id or 0
    elif not is_stage:
        node = run.node_id if run.node_id in tables.ch1.nodes else next(iter(tables.ch1_order))
        ch1_row = tables.ch1.nodes[node]
    row = next((table.get(run.point_id) for _kind, table in stage_tables if table.get(run.point_id)), None)
    if row is None:
        row = intro_row if run.point_id == intro_stage else {}
    return RunView(kinds, is_stage, chapter, side, ch1_row, node, run.point_id, row)


# The episode the screen names.
def episode_id(seen: RunView, numbers: ChapterNumbers) -> int:
    if seen.is_stage:
        return seen.point
    if seen.side is not None:
        return seen.side["point_id"]
    return numbers.episodes[seen.chapter]


# The chapter number the screen names: an EX or hard mode stage's own chapter, or 0 for other stages.
def chapter_number(seen: RunView, numbers: ChapterNumbers) -> int:
    if EX in seen.kinds or seen.row.get("hardmode"):
        return seen.row["parent_chapter_id"]
    if seen.side is not None:
        return storychap.CHAPTER_ID_OF_POINT[seen.side["point_id"]]
    return 0 if seen.is_stage else numbers.chapters[seen.chapter]


# The floor number shown. `tome_floor` is the Tome of Fate run's floor.
def floor_number(seen: RunView, run: CurrentRun, tables: HistoryTables, tome_floor: int) -> int:
    if seen.chapter != "ch1":
        return tables.chapter(seen.chapter).nodes.get(run.node_id, {}).get("floor_idx", 1)
    if TOME in seen.kinds:
        return tome_floor
    if seen.side is not None:
        return seen.side["floor_idx"]
    return 1 if seen.is_stage else tables.ch1.floors.index(seen.ch1_row["floor_id"]) + 1


# The star goals, each with whether the fight met it. `fallen_arg` replaces the fallen heroes goal's numbers.
def star_tasks(conditions: list, elapsed: Optional[float], deaths: int, hits: int, progress: Optional[dict],
               fallen_arg: Optional[list]) -> list:
    return [{"index": number, "task_type": goal["task_type"],
             "arg": fallen_arg if fallen_arg is not None and goal["task_type"] == star_conditions.HEROES_FALLEN
             else goal["arg"],
             "status": star_conditions.met(goal, elapsed, deaths, hits, progress), "value": 0,
             "task_id": goal["condition_id"]}
            for number, goal in enumerate(conditions, 1)]


# The screen's body without the squad and awards, which come from other systems.
def body(tower_id: int, seen: RunView, challenge_type: int, numbers: ChapterNumbers, floor: int,
         won: bool, tasks: list) -> dict:
    return {"tower_id": tower_id, "episode_id": episode_id(seen, numbers), "challenge_type": challenge_type,
            "param": chapter_number(seen, numbers), "floor_id": floor, "room_num": 0, "award_list": [],
            "revive_cnt": 0, "pass_floor_id": 0, "tower_pass": won, "old_max_floor": 0, "mapview_transmit": False,
            "is_choose_status": False, "choose_reward": [], "history_reward": [], "history_choose_item": [],
            "tower_task": tasks, "node_id": seen.node, "battle_buddy_data": [], "fight_time": 0,
            "damage_record": [], "add_destiny_level": 0}


# The screen sent when nothing is being played, naming only the challenge type and the side chapter left.
def cleared(challenge_type: int, chapter: int) -> dict:
    return {"tower_id": 0, "episode_id": 0, "challenge_type": challenge_type, "param": chapter, "floor_id": 0,
            "room_num": 0, "award_list": [], "revive_cnt": 0, "pass_floor_id": 0, "tower_pass": False,
            "old_max_floor": 0, "mapview_transmit": False, "is_choose_status": False, "choose_reward": [],
            "history_reward": [], "history_choose_item": [], "tower_task": [], "node_id": 0,
            "battle_buddy_data": [], "fight_time": 0, "damage_record": [], "add_destiny_level": 0}
