# What the game server remembers about the run being played on one connection.

from typing import Optional

STORY_RUN = 1    # the challenge type of an ordinary main story run, which every new connection starts with


# The current run. It lasts as long as the connection; a run is saved separately to resume after a relog.
class CurrentRun:
    # Nothing is being played yet.
    def __init__(self) -> None:
        self.point_id: Optional[int] = None    # the stage being played, for runs that are not story stages
        self.node_id: Optional[int] = None     # the story stage being played, for story runs
        self.challenge_type = STORY_RUN        # the game's CHALLENGE_TYPE, which picks its result screens
        self.team: Optional[dict] = None       # the squad entered for this run
        self.last_team: Optional[dict] = None  # the last squad used, restored when a run resumes without one
        # Which chapter's story run is on: chapter 2, chapter 3 or a side chapter. Chapter 1 sets none.
        # They are kept apart because not every change clears the others.
        self.ch2_active = False    # a chapter 2 story run
        self.ch3_active = False    # a chapter 3 story run
        self.side_active = False    # a side chapter story run
        # The stage and floor sent to the game for the story stage's trial characters.
        self.trial_point_id: Optional[int] = None
        self.trial_floor: Optional[int] = None    # and its floor in that chapter
        # After a chapter 3 retry, the later story stage the next challenge restarts from.
        self.ch3_retry_target: Optional[int] = None
        # The player chose Continue: the next room entry is told it is a continue, not a new entry.
        self.continuing = False
        # Set when a chapter 2 stage is picked or resumed, and never read (on the list of unused things).
        self.ch2_first_enter = False
        # The stage last picked, which a chapter 2 retry's special starting room checks.
        self.ch2_retry_stage: Optional[int] = None
        self.battle_args = ()    # extra values sent with the pick of a side or experience stage, for its battle

    # Ends the story or stage being played. The squad and the trial characters are kept.
    def end(self) -> None:
        self.node_id = None
        self.point_id = None
        self.ch2_active = False
        self.ch3_active = False    # a chapter 3 story run
        self.side_active = False    # a side chapter story run
        self.ch3_retry_target = None

    # Plays the stage `point_id`, which is not a story stage.
    def enter_point(self, point_id: int) -> None:
        self.point_id = point_id
        self.node_id = None

    # Uses `team` for this run, and remembers it as the last squad.
    def use_team(self, team: Optional[dict]) -> None:
        self.last_team = team
        self.team = team
