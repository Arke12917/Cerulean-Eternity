# The machine of the stage a fight is on: the story chapters, the prologue and the side stories each script their stages.

from features.new_player_intro import prologue
from features.story_data import sidestory
from features.story_data import storychap
from features.stage_machines import prologue_machine, side_story_machine, story_chapter_machine


# The stage machine choice of one fight connection.
class StageMachine:
    # `fight` is the fight session whose stage machine this is.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to
        self._ss_m = None    # the machine of the stage the fight is on, kept while the stage stays

    # Gives the machine that scripts the stage the fight is on: a story chapter, the prologue or a side story stage.
    # The machine is made on first use and kept while the stage stays; a stage that has none gives None.
    def _ss_machine(self):
        pid = self._fight.current_point_id
        if pid is not None and pid in storychap.CHAPTERS:
            return self._kept_machine(pid, lambda: story_chapter_machine.StoryChapterMachine(self._fight, pid, self._fight._sc_node_id))
        if pid == prologue.POINT_ID:
            return self._kept_machine(pid, lambda: prologue_machine.PrologueMachine(self._fight, pid))
        if pid is None or pid not in sidestory.STAGES:
            return None
        return self._kept_machine(pid, lambda: side_story_machine.SideStoryMachine(self._fight, pid))

    # The machine kept for the stage `pid`, made by `make` when none is kept or the kept one is of another stage.
    def _kept_machine(self, pid: int, make):
        if self._ss_m is None or self._ss_m.epi != pid:
            self._ss_m = make()
        return self._ss_m
