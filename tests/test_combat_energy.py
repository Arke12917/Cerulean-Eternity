# Tests of the combat energy tables and the combo link (features/combat_energy), with a made-up magic table.

import unittest
from unittest import mock

import support

# The made-up energy magic table, which has one magic.
STUBS = {"gamedata": support.stub("gamedata", DATA_DIR="data", read_json=lambda path: {"magics": {"5": {"attr": 108}}})}
MODULES = ["features.combat_energy.data", "features.combat_energy.link"]    # the modules under test
support.forget(*MODULES)
link = support.import_with("features.combat_energy.link", STUBS)    # imports the tables
data = link.data    # the tables it reads
support.forget(*MODULES)


# The energy table.
class DataTest(unittest.TestCase):
    # Magic ids become numbers; a missing file turns tracking off with a warning.
    def test_magics(self):
        self.assertEqual(data.MAGICS, {5: {"attr": 108}})
        with mock.patch.object(data.gamedata, "read_json", side_effect=OSError("gone")), \
                mock.patch("builtins.print") as printed:
            self.assertEqual(data._magics(), {})
        self.assertIn("not tracked", printed.call_args.args[0])


# The combo link.
class ComboLinkTest(unittest.TestCase):
    # A new link, charging in stage one.
    def setUp(self):
        self.link = link.ComboLink()

    # The current stage and child state.
    def state(self):
        return self.link.stage, self.link.child

    # Filling the meter readies stage one, then stage two; emptying it starts over; same stages change nothing.
    def test_meter(self):
        self.assertFalse(self.link.on_meter(0.2))
        self.assertTrue(self.link.on_meter(0.5))
        self.assertEqual(self.state(), (1, 2))
        self.assertFalse(self.link.on_meter(0.6))
        self.assertTrue(self.link.on_meter(1.0))
        self.assertEqual(self.state(), (2, 2))
        self.assertTrue(self.link.on_meter(0.0))
        self.assertEqual(self.state(), (1, 1))

    # A held link (restored in stage two) stays charging between thresholds, until the meter is full or low.
    def test_hold(self):
        self.link.hold = True
        self.link.on_meter(0.5)
        self.assertEqual(self.state(), (2, 1))
        self.link.on_meter(1.0)
        self.assertFalse(self.link.hold)

    # After a stage one burst: stage two, full or charging by the meter, or stage one when it is low.
    def test_stage_one_burst(self):
        for share, expected in ((None, (2, 1)), (0.5, (2, 1)), (1.0, (2, 2)), (0.1, (1, 1))):
            self.link = link.ComboLink()
            if share is not None:
                self.link.on_meter(share)
            self.link.stage = 1    # the burst is in stage one, even if a full meter had moved it on
            self.link.burst_start()
            self.link.burst_end()
            self.assertEqual(self.state(), expected, share)

    # A full meter during a stage one burst waits for the burst to end; a stage two burst is left to the meter.
    def test_bursts(self):
        self.link.on_meter(0.5)
        self.link.burst_start()
        self.assertFalse(self.link.on_meter(1.0))
        self.assertEqual(self.state(), (1, 3))
        self.link.stage = 2
        self.link.burst_end()
        self.assertEqual(self.state(), (2, 3))

    # Saving treats a running burst as finished: a stage one burst moves on, a stage two burst spends the meter.
    def test_final_state(self):
        self.assertEqual(self.link.final_state(), (1, 1, False))
        self.link.on_meter(1.0)
        self.link.stage = 1
        self.link.burst_start()
        self.assertEqual((self.link.final_state(), self.state()), ((2, 2, False), (1, 3)))
        self.link.stage = 2
        self.assertEqual(self.link.final_state(), (1, 1, True))


if __name__ == "__main__":
    unittest.main()
