# Tests of the current run record (features/story_run).

import unittest

import support  # noqa: F401  (sets up the import paths)
from features.story_run.state import STORY_RUN, CurrentRun


# The record of the run being played.
class CurrentRunTest(unittest.TestCase):
    # A new connection plays nothing and counts as a story run.
    def test_new(self):
        run = CurrentRun()
        self.assertEqual((run.point_id, run.node_id, run.team, run.challenge_type), (None, None, None, STORY_RUN))

    # Entering a stage leaves any story stage; ending clears the run but keeps the squad and trial characters.
    def test_enter_and_end(self):
        run = CurrentRun()
        run.node_id, run.ch2_active, run.ch3_active, run.side_active, run.ch3_retry_target = 3, True, True, True, 9
        run.enter_point(100)
        self.assertEqual((run.point_id, run.node_id, run.ch2_active), (100, None, True))
        run.use_team({"id": 1})
        run.trial_point_id, run.trial_floor, run.challenge_type = 5, 2, 10
        run.end()
        self.assertEqual((run.point_id, run.node_id, run.ch2_active, run.ch3_active, run.side_active,
                          run.ch3_retry_target), (None, None, False, False, False, None))
        self.assertEqual((run.team, run.last_team, run.trial_point_id, run.trial_floor, run.challenge_type),
                         ({"id": 1}, {"id": 1}, 5, 2, 10))


if __name__ == "__main__":
    unittest.main()
