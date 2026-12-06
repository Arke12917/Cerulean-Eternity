# Tests of what a run does when the player leaves its fight (core/run_quit): the tower is sent again for a run that can resume.

import unittest
from unittest import mock

import support  # noqa: F401 - sets the import paths
from core import run_quit


# The tests of resending the tower.
class ResendTowerTest(unittest.TestCase):
    # A connection that logs, and services that play stage 5 of a kind of run whose stage 5 belongs to tower 77.
    def setUp(self):
        self.player = mock.Mock()    # the connection, whose log lines are checked
        self.services = mock.Mock()    # the services, which name the stage and send the progress
        self.services.current_stage.return_value = 5
        self.stages = {5: {"tower_id": 77}}    # the stages of the kind of run

    # The tower of the stage is sent and the log says so, with the detail after the stage number.
    def test_resends_the_tower(self):
        run_quit.resend_tower(self.player, self.services, self.stages, "TEST", ", floor 2")
        self.services.push_progress.assert_called_once_with(77)
        self.player.log.assert_called_once_with(
            "[gate] TEST quit_scene kept the run (point_id=5, floor 2): checkpoint, tower_progress re-pushed")

    # A failing send is logged and does not stop the log of the stage.
    def test_failing_send(self):
        self.services.push_progress.side_effect = RuntimeError("gone")
        run_quit.resend_tower(self.player, self.services, self.stages, "TEST")
        self.assertEqual([call.args[0] for call in self.player.log.call_args_list], [
            "[gate] TEST checkpoint tower_progress push failed: gone",
            "[gate] TEST quit_scene kept the run (point_id=5): checkpoint, tower_progress re-pushed"])

    # A stage that is not of the kind sends and logs nothing.
    def test_other_stage(self):
        self.services.current_stage.return_value = 6
        run_quit.resend_tower(self.player, self.services, self.stages, "TEST")
        self.services.push_progress.assert_not_called()
        self.player.log.assert_not_called()


if __name__ == "__main__":
    unittest.main()
