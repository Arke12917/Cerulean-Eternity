# The chapter list and story stage list as the game receives them.

from typing import Callable, NamedTuple, Optional

import state_store
from features.story_data import storychap
from core import node_states, star_conditions


# One of the first three chapters: its story chapter and first stage, and its EX chapter and stage.
class MainChapter(NamedTuple):
    chapter: int      # the story chapter
    opening: int      # its first stage, listed as its only entry
    ex_chapter: int   # the chapter's EX chapter
    ex_stage: int     # the EX chapter's stage, listed with its stars


# Chapters 1, 2 and 3. The side chapters, 4 onwards, come from the story chapter tables.
MAIN_CHAPTERS = (MainChapter(10011, 10010100, 20011, 10010113),
                 MainChapter(10021, 10020100, 20021, 10020111),
                 MainChapter(10031, 10030100, 20031, 10030111))
# The goal kinds an EX stage's best time can settle: clearing it, and clearing it fast enough.
TIMED_GOALS = (star_conditions.PASS_FLOOR, star_conditions.FIGHT_TIME)


# The story stages of one of chapters 2 and 3. Empty tables mean the chapter's data is missing.
class StoryStages(NamedTuple):
    nodes: dict        # story stage -> its data
    next_main: dict    # main line stage -> the next one
    gap_after: dict    # main line stage -> the story-only stages that follow it
    # The EX stage whose clear opens the chapter (the chapter's real unlock condition: clear the EX stage of the chapter before it).
    # None where it is not known; the chapter's first stage is then not settled when the chapter opens.
    unlocked_by: Optional[int] = None


# Which of an EX stage's star goals its best time meets, one 0 or 1 per goal; empty if never cleared.
def ex_goals(conditions: list, best_time: Optional[float]) -> list:
    if best_time is None:
        return []
    return [1 if condition["task_type"] in TIMED_GOALS and star_conditions.met(condition, best_time) else 0
            for condition in conditions]


# How many stars an EX stage's best time has earned, or None for a stage that is not an EX stage.
def ex_star_count(account_id: str, stage: int, ex_stages: dict) -> Optional[int]:
    route = ex_stages.get(stage)
    if not route:
        return None
    best = state_store.get_ex_point_best_time(account_id, stage) if account_id else None
    return sum(ex_goals(route["star_conditions"], best))


# One chapter entry.
def _chapter(number: int, stages: list, complete: bool) -> dict:
    return {"id": number, "dp": 0, "dp_list": [], "episode_list": stages, "complete": complete}


# One stage entry in a chapter.
def _stage(stage: int, chapter: int, clears: int, stars: list) -> dict:
    return {"id": stage, "chapter_id": chapter, "complete_cnt": clears, "daily_challenge_cnt": 0,
            "buy_challenge_cnt": 0, "history_max_floor": 0, "star_staing_state": stars}


# The story and EX chapter entries of one main chapter.
def _main_entries(main: MainChapter, best_time_of: Callable, ex_stages: dict) -> list:
    best = best_time_of(main.ex_stage)
    clears = 0 if best is None else 1
    stars = ex_goals(ex_stages[main.ex_stage]["star_conditions"], best)
    return [_chapter(main.chapter, [_stage(main.opening, main.chapter, 0, [])], False),
            _chapter(main.ex_chapter, [_stage(main.ex_stage, main.ex_chapter, clears, stars)], clears > 0)]


# Marks the entry of chapter `number` complete, if it is listed.
def _complete(chapters: list, number: int) -> None:
    for chapter in chapters:
        if chapter.get("id") == number:
            chapter["complete"] = True


# Chapters 1 to 3 and their EX chapters. `loaded` says which of chapters 2 and 3 have data.
# A listed later chapter marks the one before it complete; chapter 3 is complete once its last stage is.
def main_chapters(best_time_of: Callable, ex_stages: dict, loaded: tuple, last_stage: Optional[int],
                  finished: set) -> list:
    chapters = _main_entries(MAIN_CHAPTERS[0], best_time_of, ex_stages)
    for before, main, present in zip(MAIN_CHAPTERS, MAIN_CHAPTERS[1:], loaded):
        if present:
            _complete(chapters, before.chapter)
            chapters.extend(_main_entries(main, best_time_of, ex_stages))
    if last_stage in finished:
        _complete(chapters, MAIN_CHAPTERS[2].chapter)
    return chapters


# The next main line stage after the furthest finished one, and the story-only stages that are still open.
# The open story-only stages are those after every finished main stage, not just the furthest one: the game follows the map stage by stage
# and stops at the first stage the list leaves out, so a story-only stage the player skipped must stay listed once they are further on.
# `finished` are the finished stages, `next_main` and `gap_after` the chapter's tables. Returns (next main stage or None, story-only stages in order).
def _next_and_gaps(finished: list, next_main: dict, gap_after: dict) -> tuple[Optional[int], list]:
    main_line = sorted(node for node in finished if node in next_main)
    if not main_line:
        return None, []
    gaps = [gap for node in main_line for gap in gap_after.get(node, [])]
    return next_main.get(main_line[-1]), gaps


# Chapter 1's stages: the finished ones, then the next main stage and the story stages not finished yet, opened.
def first_chapter_nodes(finished: list, next_main: dict, gap_after: dict) -> list:
    nodes = [{"node_id": node, "state": node_states.FINISHED} for node in finished]
    next_stage, gaps = _next_and_gaps(finished, next_main, gap_after)
    if next_stage and next_stage not in finished:
        nodes.append({"node_id": next_stage, "state": node_states.UNLOCKED})
    nodes.extend({"node_id": gap, "state": node_states.UNLOCKED} for gap in gaps if gap not in finished)
    return nodes


# Adds the stages of chapter 2 or 3 to `nodes`. Its first stage always counts as finished, which opens it.
# Returns the stages added.
def add_chapter_nodes(nodes: list, finished: list, chapter: StoryStages) -> list:
    listed = {node["node_id"] for node in nodes}    # what was listed before this chapter
    done = sorted({node for node in finished if node in chapter.nodes} | {min(chapter.nodes)})
    added = []

    # Lists one stage and remembers it as added.
    def add(node: int, state: int) -> None:
        nodes.append({"node_id": node, "state": state})
        added.append(node)

    for node in done:
        if node not in listed:
            add(node, node_states.FINISHED)
    next_stage, gaps = _next_and_gaps(done, chapter.next_main, chapter.gap_after)
    if next_stage and next_stage not in done and next_stage not in listed:
        add(next_stage, node_states.UNLOCKED)
    for gap in gaps:
        if gap not in done and gap not in listed:
            add(gap, node_states.UNLOCKED)
    return added


# Adds stages as finished that are not listed yet. Returns the stages added.
def add_finished(nodes: list, stages: list) -> list:
    listed = {node["node_id"] for node in nodes}
    added = [stage for stage in stages if stage not in listed]
    nodes.extend({"node_id": stage, "state": node_states.FINISHED} for stage in added)
    return added


# Adds the side chapters' stages. Returns the ones added as finished.
def add_side_nodes(nodes: list, finished: set) -> list:
    listed = {node["node_id"] for node in nodes}
    added = []
    for node, state in storychap.node_list_states(finished):
        if node not in listed:
            nodes.append({"node_id": node, "state": state})
            listed.add(node)
            if state == node_states.FINISHED:
                added.append(node)
    return added
