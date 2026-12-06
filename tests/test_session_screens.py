# Tests of the fight server's messages, the single stage results, the basic answers and the run Light Dust.

import unittest
from unittest import mock

import support

STORE = mock.Mock()    # stands in for state_store
# The modules under test, rebuilt around the stand-ins.
MODULES = ["features.fight_link.gate", "features.stage_results.gate", "features.connection_basics.gate",
           "features.tome_of_fate.light_dust"]
STUBS = {"state_store": STORE,    # what the real modules are replaced with
         "features.tome_of_fate.data": support.stub("features.tome_of_fate.data", LIGHT_DUST_ITEM=31)}
support.forget(*MODULES, "features.tome_of_fate.data")
fight_link = support.import_with("features.fight_link.gate", STUBS)             # the fight's messages
results_gate = support.import_with("features.stage_results.gate", STUBS)        # single stage results
basics = support.import_with("features.connection_basics.gate", STUBS)          # heartbeat and growth answers
light_dust = support.import_with("features.tome_of_fate.light_dust", STUBS)     # the run's Light Dust
support.forget(*MODULES, "features.tome_of_fate.data")


# The fight server's messages.
class FightLinkTest(unittest.TestCase):
    # A player whose fight server counts room exits.
    def setUp(self):
        self.player = support.RecordingPlayer()
        self.fight = mock.Mock()
        self.grant = mock.Mock()
        self.link = fight_link.FightLink(self.player, fight_link.FightLinkServices(lambda: self.fight, self.grant))

    # A move notes the room left before it is sent, even without a fight server or when noting it fails.
    def test_move(self):
        self.link.push_tp_room({"room_num": 2})
        self.fight.achievement_notes._note_room_exit_achievements.assert_called_once()
        self.fight.achievement_notes._note_room_exit_achievements.side_effect = KeyError("x")
        self.link.push_tp_room({"room_num": 3})
        self.assertTrue(any("failed" in line for line in self.player.lines()))
        self.fight = None
        self.link.push_tp_room({"room_num": 4})
        self.assertEqual(self.player.sent(), ["gs2c_tp_room"] * 3)

    # Room details and doors are sent as the game expects them.
    def test_room_and_doors(self):
        self.link.push_room_info({"room_num": 1, "room_id": 5})
        self.assertEqual(self.player.first("gs2c_refresh_roominfo_battle"),
                         {"room_info": {"room_num": 1, "room_id": 5}})
        self.link.push_lock(1, 2, 1)
        self.assertEqual(self.player.first("gs2c_update_lock_info"),
                         {"room_num": 1, "target_room_num": 2, "lock_status": True})
        self.link.push_lock(1, 2, 0)
        self.assertIn("LOCK, both", self.player.lines()[-1])

    # A chest's items are given without a pop-up, and only with an account.
    def test_chest(self):
        self.link.grant_chest(9, {1: 2})
        self.grant.assert_called_once_with({1: 2}, popup=False)
        self.player.account_id = ""
        self.link.grant_chest(9, {1: 2})
        self.assertEqual(self.grant.call_count, 1)


# Single stage results.
class StageResultsTest(unittest.TestCase):
    # Stage 7 is a try-out being played; stages 1 to 5 run on their own, one of each kind.
    def setUp(self):
        STORE.reset_mock()
        self.player = support.RecordingPlayer()
        self.run = mock.Mock(point_id=7)
        fields = {name: mock.Mock() for name in results_gate.ResultServices._fields}
        fields["tryout_stages"] = {7: {"tower_id": 70}, 8: {"tower_id": 80}}
        fields["own_stages"] = {1: {"mobius_id": 3}, 2: {"hardmode": True}, 3: {"ponder_battle": 1},
                                4: {"minesweeper_battle": 1}, 5: {"tower_id": 50}}
        fields["record_experience"].return_value = [11, 12]
        self.services = results_gate.ResultServices(**fields)
        self.results = results_gate.StageResults(self.player, self.run, self.services)

    # A try-out is saved and counted by both trials; the screen is only sent for the stage being played.
    def test_tryout(self):
        self.results.tryout_passed(8, 4.0)
        self.results.tryout_passed(7)
        self.services.push_progress.assert_not_called()
        self.results.tryout_passed(7, 4.5, damage_record="d")
        self.services.push_progress.assert_called_once_with(70, elapsed_time=4.5, damage_record="d",
                                                            point_win_result=True)
        self.assertEqual((STORE.mark_episode_passed.call_count, self.services.outfit_trial.call_count,
                          self.services.character_trial.call_count), (3, 3, 3))
        self.player.account_id = ""
        self.results.tryout_passed(7)
        self.assertEqual(STORE.mark_episode_passed.call_count, 3)

    # Losses, unknown stages and missing accounts do nothing.
    def test_ignored(self):
        self.results.own_stage_ended(5, False)
        self.results.own_stage_ended(99, True)
        self.player.account_id = ""
        self.results.own_stage_ended(5, True)
        self.services.record_experience.assert_not_called()

    # Each kind of win goes to the feature it belongs to, with the fight's result.
    def test_kinds(self):
        for stage, name in ((1, "forsaken"), (2, "hard_mode"), (3, "ponder")):
            self.results.own_stage_ended(stage, True, 9.0, "d", 1, 2, {3: 4})
            called = getattr(self.services, name).call_args.args
            self.assertEqual((called[0], tuple(called[2])), (stage, (9.0, "d", 1, 2, {3: 4})), name)
        self.results.own_stage_ended(4, True, 9.0, "d", 1, 2, {3: 4})
        self.assertEqual(self.services.minesweeper.call_args.args,
                         (4, {"minesweeper_battle": 1}, 9.0, "d", 1, 2, {3: 4}))
        self.services.record_experience.assert_not_called()

    # Other wins count for the Quest tab and show the result, whose error does not stop the tasks.
    def test_experience(self):
        self.services.push_progress.side_effect = KeyError("x")
        self.results.own_stage_ended(5, True, 9.0, "d", 1)
        self.services.record_experience.assert_called_once_with(5)
        self.assertEqual([call.args for call in self.services.push_experience_task.call_args_list], [(11,), (12,)])
        self.assertTrue(any("push failed" in line for line in self.player.lines()))


# The basic answers and the Light Dust.
class BasicsAndDustTest(unittest.TestCase):
    # A new player.
    def setUp(self):
        self.player = support.RecordingPlayer()

    # The heartbeat is answered and the growth question has empty lists; both are registered.
    def test_basics(self):
        answers = basics.ConnectionBasics(self.player)
        router = mock.Mock()
        answers.register(router)
        self.assertEqual([call.args[0] for call in router.add.call_args_list],
                         ["c2gs_heartbeat", "c2gs_settlement_growth_info"])
        answers._on_heartbeat(mock.Mock())
        self.assertEqual(self.player.first("reply"), {"errcode": 0})
        self.player.events.clear()
        answers._on_growth_info(mock.Mock())
        self.assertEqual(self.player.first("reply"), {"talent_trees": [], "battle_skill_list": []})

    # The amount does not exist until set; it is only sent when asked and with an account.
    def test_light_dust(self):
        dust = light_dust.RunLightDust(self.player)
        self.assertFalse(hasattr(dust, "amount"))
        dust.set("5")
        self.assertEqual(self.player.first("gs2c_virtual_res_update"), {"id": 31, "count": 5, "source": 0})
        dust.set(6, notify=False)
        self.player.account_id = ""
        dust.set(7)
        self.assertEqual((dust.amount, self.player.sent()), (7, ["gs2c_virtual_res_update"]))


if __name__ == "__main__":
    unittest.main()
