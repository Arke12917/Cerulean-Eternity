# The story tables the run history is read with, for chapters 1 to 3. Backtracking exists only in these chapters.

from typing import Callable, NamedTuple, Optional

# The chapters with a saved run history. Each name is also the history's file name.
CHAPTER_SCOPES = ("ch1", "ch2", "ch3")


# One chapter's rooms and story stages.
class Chapter(NamedTuple):
    nodes: dict           # story stage -> its row, with its first and last room id and its floor
    floor_key: str        # the row's floor field: chapter 1 calls it "floor_id", chapters 2 and 3 "scene_map"
    rooms: dict           # floor -> room number -> {"logic_num": room id}
    floors: list          # the chapter's floors, in order
    # Rooms with their own "continue the stage" event. A run does not resume into one where nothing else happened.
    continue_rooms: set

    # The room id of a floor's room number, or None.
    def room_id(self, floor, room: Optional[int]) -> Optional[int]:
        row = (self.rooms.get(floor, {}) or {}).get(room)
        return row.get("logic_num") if row else None


# Every table the history needs.
class HistoryTables(NamedTuple):
    ch1: Chapter                # chapter 1
    ch2: Chapter                # chapter 2
    ch3: Chapter                # chapter 3
    ch1_order: dict             # chapter 1 stage -> its place on the main line, as its numbers are not in order
    early_finish_rooms: set     # chapter 2 rooms counted as cleared before their stage's last part is done
    shared_floors: frozenset    # chapter 3 floors whose stages walk the same rooms
    room_owner: Callable        # (floor, room number) -> the stage a room on such a floor belongs to, or None

    # The chapter of a scope, or None for any other kind of run.
    def chapter(self, scope: str) -> Optional[Chapter]:
        return getattr(self, scope) if scope in CHAPTER_SCOPES else None


# Chapter 1's stages numbered along its main line, from `first` and following `next_main`.
def main_line_order(first: int, next_main: dict) -> dict:
    order, stage = {}, first
    while stage is not None:
        order[stage] = len(order)
        stage = next_main.get(stage)
    return order
