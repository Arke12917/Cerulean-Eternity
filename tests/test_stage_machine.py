# Tests of the choice of the stage machine of a fight (features/fight_rooms/fight_stage_machine).

import types
import unittest
from unittest import mock

import support


# A made-up machine that remembers the stage it was made for.
class FakeMachine:
    # `fight` is the session, `epi` the stage and `node` the story node, if the kind takes one.
    def __init__(self, fight, epi, node=None):
        self.fight = fight    # the fight session
        self.epi = epi    # the stage
        self.node = node    # the story node


# The made-up story chapters: stage 10 is a story chapter stage.
CHAPTERS = support.stub("storychap", CHAPTERS={10: {}})
# The made-up story chapter machine module, whose machine is the one that remembers its node.
CHAPTER_MACHINE = support.stub("features.stage_machines.story_chapter_machine", StoryChapterMachine=FakeMachine)
# The made-up prologue: its stage is 20.
PROLOGUE = support.stub("prologue", POINT_ID=20)
# The made-up prologue machine module.
PROLOGUE_MACHINE = support.stub("features.stage_machines.prologue_machine", PrologueMachine=FakeMachine)
# The made-up side stories: stage 30 is a side story stage.
SIDE = support.stub("sidestory", STAGES={30: {}})
# The made-up side story machine module.
SIDE_MACHINE = support.stub("features.stage_machines.side_story_machine", SideStoryMachine=FakeMachine)
# What the real modules are replaced with.
STUBS = {"features.story_data.storychap": CHAPTERS, "features.new_player_intro.prologue": PROLOGUE, "features.story_data.sidestory": SIDE, "features.stage_machines.story_chapter_machine": CHAPTER_MACHINE,
         "features.stage_machines.prologue_machine": PROLOGUE_MACHINE, "features.stage_machines.side_story_machine": SIDE_MACHINE}
# The module of the class, which is forgotten around the import.
support.forget("features.fight_rooms.fight_stage_machine", *STUBS)
with mock.patch("builtins.print"):
    fight_stage_machine = support.import_with("features.fight_rooms.fight_stage_machine", STUBS)    # the module under test
support.forget("features.fight_rooms.fight_stage_machine")


# The tests of the choice.
class StageMachineTest(unittest.TestCase):
    # A fight on no stage yet, node 4 of the story.
    def setUp(self):
        self.fight = types.SimpleNamespace(current_point_id=None, _sc_node_id=4)
        self.stage = fight_stage_machine.StageMachine(self.fight)

    # A story chapter stage gets a story chapter machine that knows the node.
    def test_story_chapter(self):
        self.fight.current_point_id = 10
        machine = self.stage._ss_machine()
        self.assertEqual((machine.epi, machine.node, machine.fight), (10, 4, self.fight))

    # The prologue stage gets its own machine, and a side story stage the side story machine.
    def test_prologue_and_side_story(self):
        self.fight.current_point_id = 20
        self.assertIsInstance(self.stage._ss_machine(), FakeMachine)
        self.assertIsNone(self.stage._ss_machine().node)
        self.fight.current_point_id = 30
        self.assertEqual(self.stage._ss_machine().epi, 30)

    # The machine is kept while the stage stays, and made again when the stage changes.
    def test_machine_is_kept_per_stage(self):
        self.fight.current_point_id = 30
        first = self.stage._ss_machine()
        self.assertIs(self.stage._ss_machine(), first)
        self.fight.current_point_id = 10
        self.assertIsNot(self.stage._ss_machine(), first)

    # A stage without a machine, or no stage, gives none.
    def test_no_machine(self):
        self.assertIsNone(self.stage._ss_machine())
        self.fight.current_point_id = 99
        self.assertIsNone(self.stage._ss_machine())


if __name__ == "__main__":
    unittest.main()
