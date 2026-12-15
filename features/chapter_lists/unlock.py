# Which main line chapters an account has unlocked, from the unlock conditions of the client's own chapter table.
# The game takes the chapters of the list it receives as the ones the player has reached: its "Current Chapter" card of the Memory of Babel Tower
# and its "Go To" button both open the highest main line chapter in that list, so a list that holds a locked chapter sends the player there.

import os
from typing import Callable, Dict, List, NamedTuple

import gamedata

# The data file: {"conditions": {chapter id: [{"type", "param", "value"}]}}, made from the client's chapter and condition tables.
PATH = os.path.join(gamedata.DATA_DIR, "chapter_unlock_conditions.json")
# The client's condition types that a main line chapter uses.
EPISODE_PASSED = 1024    # cond_episode_had_pass: the stage in "param" was cleared
PLAYER_LEVEL = 1008      # cond_player_lv_reach: the Seer level in "value" was reached
NODE_FINISHED = 1083     # cond_chapter_node_finish: the story stage in "param" was finished


# What an account has done, as far as a chapter's conditions ask.
class Progress(NamedTuple):
    stage_cleared: Callable[[int], bool]    # whether a stage (an EX stage, for the main line) was cleared
    seer_level: int                         # the account's Seer level
    finished: set                           # the story stages the account finished


# The conditions of every main line chapter, {chapter id: [condition rows]}; empty if the file cannot be read, which keeps every chapter in the list.
def load_conditions() -> Dict[int, List[dict]]:
    try:
        return {int(chapter): rows for chapter, rows in gamedata.read_json(PATH)["conditions"].items()}
    except Exception as error:
        print(f"[gate] WARNING: could not load {PATH}: {error}; every chapter stays in the chapter list")
        return {}


CONDITIONS = load_conditions()    # the main line chapters' conditions


# Whether one condition row holds for `progress`.
# A condition type this does not know holds, so a chapter is never hidden for a reason the server cannot check.
def condition_met(row: dict, progress: Progress) -> bool:
    if row["type"] == EPISODE_PASSED:
        return progress.stage_cleared(row["param"])
    if row["type"] == PLAYER_LEVEL:
        return progress.seer_level >= row["value"]
    if row["type"] == NODE_FINISHED:
        return row["param"] in progress.finished
    return True


# `chapters` (chapter entries as the list sends them) without the main line chapters whose conditions do not all hold.
# A chapter with no row in `conditions` is not a main line chapter (an EX chapter, a side story, hard mode) and stays.
def unlocked_chapters(chapters: List[dict], conditions: Dict[int, List[dict]], progress: Progress) -> List[dict]:
    return [chapter for chapter in chapters
            if all(condition_met(row, progress) for row in conditions.get(chapter.get("id"), []))]
