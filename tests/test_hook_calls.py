# Tests of the calls into a running fight: the gate's guide report, the co-op result and the curse ring events.

import types
import unittest
from unittest import mock

import support

# The made-up boss stages: stage 7 is a joint operation, stage 8 is not.
BOSS = support.stub("features.boss_challenge.data", STAGES={7: {"joint": True}, 8: {}})
# The module of the gate calls, which is forgotten around the import.
support.forget("features.fight_connection.fight_gate_calls", "features.boss_challenge.data")
with mock.patch("builtins.print"):
    fight_gate_calls = support.import_with("features.fight_connection.fight_gate_calls", {"features.boss_challenge.data": BOSS})
support.forget("features.fight_connection.fight_gate_calls")
# The module of the curse ring events, which needs no made-up data.
from features.tome_of_fate import fight_curse_events  # noqa: E402


# A made-up fight session holding what the calls reach.
class FakeFight(support.RecordingPlayer):
    # Starts on the joint stage 7 with a battle task that waits for guides 3 and 4.
    def __init__(self):
        super().__init__("a")
        self.current_point_id = 7    # the stage
        self.battle_task_pending = True    # whether the battle task waits for guides
        self.battle_task_pending_since = 5.0    # since when it waits
        self._battle_task_pending_guide_ids = {3, 4}    # the guides it waits for
        self._boss_fight_start_time = 1.0    # when the boss fight started
        self._hero_uuid_to_buddy_id = {10: 1, 11: 2, 12: 3}    # the heroes of the squad
        self.task_banner = mock.Mock()    # the battle task banner
        self.combat = mock.Mock()    # the hero combat
        self.combat._build_damage_record.return_value = {"dmg": 1}
        self.gate = mock.Mock()    # the gate session
        self.tome = types.SimpleNamespace(
            _curse_ring_enemy_uuids={5, 6}, _curse_ring_dead_heroes={12, 11, 99}, _owned_buff_args=lambda buff: [("30",), None, (None,)],
            _gain_light_dust=mock.Mock())    # the Tome state

    # The gate session, which this made-up fight has set.
    def _gate_session(self):
        return self.gate


# The tests of the calls from the gate and the co-op lobby.
class GateCallsTest(unittest.TestCase):
    # A fight with the calls of its gate.
    def setUp(self):
        self.fight = FakeFight()
        self.calls = fight_gate_calls.GateCalls(self.fight)

    # A guide that the battle task waits for is crossed off; the last one releases the task.
    def test_guides_release_the_battle_task(self):
        self.calls.on_guide_completed(3)
        self.assertEqual(self.fight._battle_task_pending_guide_ids, {4})
        self.fight.task_banner._push_battle_task.assert_not_called()
        self.calls.on_guide_completed(4)
        self.assertFalse(self.fight.battle_task_pending)
        self.assertIsNone(self.fight.battle_task_pending_since)
        self.fight.task_banner._push_battle_task.assert_called_once_with()

    # A guide that nothing waits for changes nothing.
    def test_other_guide_is_ignored(self):
        self.calls.on_guide_completed(9)
        self.assertEqual(self.fight._battle_task_pending_guide_ids, {3, 4})
        self.fight.battle_task_pending = False
        self.calls.on_guide_completed(3)
        self.assertEqual(self.fight._battle_task_pending_guide_ids, {3, 4})

    # A failure of the push is logged and does not reach the gate.
    def test_guide_failure_is_logged(self):
        self.fight._battle_task_pending_guide_ids = {3}
        self.fight.task_banner._push_battle_task.side_effect = RuntimeError("boom")
        self.calls.on_guide_completed(3)
        self.assertTrue(any("on_guide_completed failed (guide_id=3): boom" in line for line in self.fight.lines()))

    # The result of a won joint operation goes to the gate session with the damage record, and the boss clock is cleared.
    def test_result_of_a_joint_operation(self):
        self.calls.coop_push_result(88)
        self.fight.gate.bosses.finish.assert_called_once_with(7, 88, damage_record={"dmg": 1}, won=True)
        self.assertIsNone(self.fight._boss_fight_start_time)

    # A stage that is not a joint operation, or a fight without a gate session, sends nothing.
    def test_result_needs_a_joint_stage_and_a_gate(self):
        self.fight.current_point_id = 8
        self.calls.coop_push_result(88)
        self.fight.gate.bosses.finish.assert_not_called()
        self.fight.current_point_id = 7
        self.fight.gate = None
        self.calls.coop_push_result(88)
        self.assertEqual(self.fight._boss_fight_start_time, 1.0)


# The tests of the curse ring events.
class CurseEventsTest(unittest.TestCase):
    # A fight with the events of its curse ring.
    def setUp(self):
        self.fight = FakeFight()
        self.events = fight_curse_events.CurseEvents(self.fight)

    # A marked enemy that is defeated gives the Light Dust of the Life-stealer card, once.
    def test_marked_enemy_gives_light_dust(self):
        self.events._on_enemy_defeated(5, "skill")
        self.fight.tome._gain_light_dust.assert_called_once_with(30)
        self.assertEqual(self.fight.tome._curse_ring_enemy_uuids, {6})
        self.events._on_enemy_defeated(5, "skill")
        self.fight.tome._gain_light_dust.assert_called_once()

    # An enemy that the curse ring did not mark, or none at all, gives nothing.
    def test_unmarked_enemy_gives_nothing(self):
        self.events._on_enemy_defeated(77, "skill")
        self.events._on_enemy_defeated(None, "skill")
        self.fight.tome._gain_light_dust.assert_not_called()

    # Without the card (no amount) nothing is given, but the enemy is still crossed off.
    def test_without_the_card(self):
        self.fight.tome._owned_buff_args = lambda buff: []
        self.events._on_enemy_defeated(6, "skill")
        self.fight.tome._gain_light_dust.assert_not_called()
        self.assertEqual(self.fight.tome._curse_ring_enemy_uuids, {5})

    # Only heroes of the squad count as downed, in order.
    def test_downed_heroes(self):
        self.assertEqual(self.events.downed_hero_uuids(), [11, 12])


if __name__ == "__main__":
    unittest.main()
