# Tests of the hero energy, damage tally, deaths and mode buffs of a fight (features/battle_team/fight_combat and fight_buffs).

import types
import unittest
from unittest import mock

import support

# The made-up energy data: attribute numbers as in the game, and three magics (an ultimate gain, a combo gain and a ratio gain).
ENERGY = support.stub(
    "features.combat_energy.data", ULT=108, ULT_MAX=109, COMBO=159, COMBO_MAX=160, GOD_UUID=9999, REMOVE_ACTION=15, BURST_MAGIC=1999254,
    MAGICS={
        1: dict(attr=108, vals=[10, 20], value_type=1, ratio_attr=None, set_type=1, limit_value=0, limit_divide=0),
        2: dict(attr=159, vals=[300], value_type=1, ratio_attr=None, set_type=1, limit_value=0, limit_divide=0),
        3: dict(attr=108, vals=[500], value_type=1, ratio_attr=109, set_type=1, limit_value=50, limit_divide=10),
        4: dict(attr=108, vals=[40], value_type=1, ratio_attr=None, set_type=2, limit_value=0, limit_divide=0),
        5: dict(attr=108, vals=[30], value_type=1, ratio_attr=None, set_type=1, limit_value=0, limit_divide=0, kind="recovery"),
        6: dict(attr=108, vals=[30], value_type=2, ratio_attr=None, set_type=1, limit_value=0, limit_divide=0),
    })


# A made-up combo link that records the meter readings and the bursts.
class FakeLink:
    # Starts with the meter stage not known yet.
    def __init__(self):
        self.energy_stage = -1    # the meter stage, -1 before a reading
        self.stage = 1    # the link stage
        self.child = 0    # the link child state
        self.hold = False    # whether stage two is held
        self.readings = []    # the meter shares read
        self.bursts = []    # "start" and "end" in order

    # Records a meter share.
    def on_meter(self, share):
        self.readings.append(round(share, 3))
        return True

    # Records a burst start.
    def burst_start(self):
        self.bursts.append("start")

    # Records a burst end.
    def burst_end(self):
        self.bursts.append("end")


# The made-up modules the combat classes import.
STUBS = {
    "features.combat_energy.data": ENERGY,
    "features.combat_energy.link": support.stub("features.combat_energy.link", ComboLink=FakeLink),
    "features.fight_connection.data": support.stub("features.fight_connection.data", DODGE_NOISE_MAGICS={99}),
    "features.achievements.rules": support.stub("features.achievements.rules", KILL_BY_KINDS={4}),
    "features.material_stages.data": support.stub("features.material_stages.data", STAGES={5}),
    "features.head_librarian.data": support.stub("features.head_librarian.data", STAGES={6}),
    "features.brute_force.data": support.stub("features.brute_force.data", STAGES={8}, TIER_BY_STAGE={8: 3}),
    "features.multiverse.rules": support.stub("features.multiverse.rules", buff_ids=lambda point: [7] if point == 9 else []),
    "features.tome_of_fate.fight_data": support.stub("features.tome_of_fate.fight_data", OPTION_BUFFS={
        1: {"Type": 47, "Arg": [5]}, 2: {"Type": 1, "Arg": [5]}}),
    "features.roster.potential_toggle": support.stub("potential_toggle", run_limits=lambda account: ("limits", account)),
    "core.seri": support.stub("core.seri", pack=lambda *args: args),
}
# The modules of the combat classes, which are forgotten around the import.
MODULES = ["features.battle_team.fight_combat", "features.battle_team.fight_buffs"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_combat = support.import_with("features.battle_team.fight_combat", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session holding the state the hero combat reads.
class FakeFight(support.RecordingPlayer):
    _COMBO_BASES = ((1000, 403210032, 1), (850, 199916908, 1), (400, 403210031, 1), (0, 199916907, 1))    # as in the real session
    _COMBO_STEPS = ((40, 102102702), (10, 1027428), (5, 1027427), (1, 1027416))    # as in the real session
    _MAGIC_ACTION_START = 1    # the report of a magic starting
    _MAGIC_ACTION_START_END = 2    # the report of its end
    _MAGIC_ACTION_SET_NPC_STATUS = 25    # the report of a unit's status
    _CHAR_STATE_DIE = 5    # the status of a dead unit

    # Starts with hero uuid 1 (buddy 11) in a fight on stage 3.
    def __init__(self):
        super().__init__("a")
        self.current_point_id = 3    # the stage
        self.hero_uuid = 1    # the hero
        self._hero_uuid_to_buddy_id = {1: 11}    # the heroes
        self._damage_tally = {}    # the damage by hero and kind
        self._magic_damage_count = 0    # the damage pairs seen
        self._hero_hit_magics = {}    # the magics that hit heroes
        self._last_damager = {}    # who last hit each unit
        self._died_hero_uuids = set()    # the heroes that died
        self._revived_hero_uuids = set()    # the heroes revived after dying
        self._revive_cnt = 0    # the revives
        self._hero_hp = {}    # the hero hit points
        self._weekly_hp_max = {}    # the hero full hit points
        self._energy_ult = {1: 50.0}    # the ultimate meters
        self._energy_ult_max = {1: 100.0}    # their sizes
        self._energy_extra = {}    # the gain and spend bonuses
        self._npc_info = {}    # the units' (unit, kind, camp)
        self._linear_magic_hist = {}    # the magics counted on a linear stage
        self._infinite_floor_idx = 2    # the endless floor
        self.tome = types.SimpleNamespace(
            _curse_ring_dead_heroes=set(), _curse_ring_fight_damaged=False, _credit_light_dust_markers=mock.Mock(),
            _tome_achievement=mock.Mock())    # the Tome of Fate state
        self.gate = None    # the gate session
        self.replies = []    # the answers sent
        self.trained = []    # the training damage
        self.flushed = 0    # the training flushes
        self.defeated = []    # the enemies defeated
        self.training = self    # the training room, which here is the fake itself as it records what the tally asks of it

    # The gate session, if any.
    def _gate_session(self):
        return self.gate

    # Records an answer.
    def send_reply(self, name, session_id, body, proto_id):
        self.replies.append((name, session_id, body, proto_id))

    # Records training damage.
    def _train_add(self, attacker, delta):
        self.trained.append((attacker, delta))

    # Records a training flush.
    def _train_flush(self):
        self.flushed += 1

    # The curse ring events, which this made-up fight answers itself.
    @property
    def curse_events(self):
        return self

    # Records a defeated enemy.
    def _on_enemy_defeated(self, uuid, source):
        self.defeated.append((uuid, source))


# A made-up request as the router hands it over.
def request(body):
    return types.SimpleNamespace(name="c2gs_x", proto_id=7, session_id=5, body=body)


# The hero combat's behaviour.
class HeroCombatTest(unittest.TestCase):
    # Starts a hero combat on a fresh fight.
    def setUp(self):
        self.fight = FakeFight()
        self.combat = fight_combat.HeroCombat(self.fight)

    # The method names of the scene calls sent, in order.
    def calls(self):
        return [body["method"] for kind, body in self.fight.events if kind == "gs2c_call_scene"]

    # An ultimate gain adds the value of the magic's level, capped at the meter's size, and only for a living hero.
    def test_ultimate_gain(self):
        self.combat._energy_apply({"magic_id": 1, "target_uuid": 1, "magic_level": 2})
        self.assertEqual(self.fight._energy_ult[1], 70.0)
        self.combat._energy_apply({"magic_id": 1, "target_uuid": 1, "magic_level": 99})
        self.assertEqual(self.fight._energy_ult[1], 90.0)
        self.combat._energy_apply({"magic_id": 1, "target_uuid": 1, "magic_level": 1})
        self.assertEqual(self.fight._energy_ult[1], 100.0)
        self.fight._energy_ult[1] = 10.0
        self.fight._died_hero_uuids.add(1)
        self.combat._energy_apply({"magic_id": 1, "target_uuid": 1, "magic_level": 1})
        self.assertEqual(self.fight._energy_ult[1], 10.0)
        self.fight._revived_hero_uuids.add(1)
        self.combat._energy_apply({"magic_id": 1, "target_uuid": 1, "magic_level": 1})
        self.assertEqual(self.fight._energy_ult[1], 20.0)

    # The gain bonus of the hero scales a gain.
    def test_ultimate_bonus(self):
        self.fight._energy_extra[1] = (5000.0, 0.0)
        self.combat._energy_apply({"magic_id": 1, "target_uuid": 1, "magic_level": 1})
        self.assertEqual(self.fight._energy_ult[1], 65.0)

    # Unknown magics, other targets and ratio value types change nothing; a ratio value type is logged once.
    def test_ignored(self):
        self.combat._energy_apply({"magic_id": 404, "target_uuid": 1})
        self.combat._energy_apply({"magic_id": 1, "target_uuid": 2})
        self.combat._energy_apply({"magic_id": 2, "target_uuid": 1})
        self.combat._energy_apply({"magic_id": 6, "target_uuid": 1})
        self.combat._energy_apply({"magic_id": 6, "target_uuid": 1})
        self.assertEqual(self.fight._energy_ult[1], 50.0)
        self.assertEqual(len([line for line in self.fight.lines() if "not modelled" in line]), 1)

    # A set type of two sets the meter, and a recovery drains it.
    def test_set_and_recovery(self):
        self.combat._energy_apply({"magic_id": 4, "target_uuid": 1})
        self.assertEqual(self.fight._energy_ult[1], 40.0)
        self.combat._energy_apply({"magic_id": 5, "target_uuid": 1})
        self.assertEqual(self.fight._energy_ult[1], 10.0)

    # A ratio gain scales with how far the attacker's meter size is above the limit.
    def test_ratio_gain(self):
        self.fight._energy_ult_max[2] = 150.0
        self.combat._energy_apply({"magic_id": 3, "target_uuid": 1, "uuid": 2})
        self.assertEqual(self.fight._energy_ult[1], 50.5)
        self.combat._energy_apply({"magic_id": 3, "target_uuid": 1, "uuid": 77})
        self.assertEqual(self.fight._energy_ult[1], 50.5)
        self.assertIn("not known", self.fight.lines()[-1])

    # A change of the meter is logged with its levels, and the log stops after six hundred lines.
    def test_energy_log_and_limit(self):
        self.combat._energy_apply({"magic_id": 1, "target_uuid": 1, "magic_level": 2})
        self.assertTrue(any("[fs] ENERGY uuid=1 attr=" in line and "50.00->70.00 magic=1 lvl=2" in line for line in self.fight.lines()))
        self.assertEqual(self.combat._energy_log_n, 1)
        self.combat._energy_log_n = 600
        before = len(self.fight.lines())
        self.combat._energy_apply({"magic_id": 1, "target_uuid": 1, "magic_level": 1})
        self.assertEqual(len(self.fight.lines()), before)
        self.assertEqual(self.combat._energy_log_n, 600)

    # A magic that scales by an attacker attribute the server does not know is logged once, however often it comes.
    def test_unknown_attacker_attribute_logged_once(self):
        self.combat._energy_apply({"magic_id": 3, "target_uuid": 1, "uuid": 77})
        self.combat._energy_apply({"magic_id": 3, "target_uuid": 1, "uuid": 77})
        self.assertEqual(len([line for line in self.fight.lines() if "scales by attacker attr" in line and "of 77, not known" in line]), 1)
        self.assertEqual(self.fight._energy_ult[1], 50.0)

    # The combo meter belongs to the God unit and its readings go to the link.
    def test_combo_meter(self):
        self.combat._energy_apply({"magic_id": 2, "target_uuid": 1})
        self.assertIsNone(self.combat._energy_combo)
        self.combat._energy_apply({"magic_id": 2, "target_uuid": 9999})
        self.assertEqual(self.combat._energy_combo, 300.0)
        self.assertEqual(self.combat._link.readings, [0.0, 0.3])

    # The test rigs push the casts that fill or set the combo meter.
    def test_rigs(self):
        self.combat._rig_push_combo_energy()
        self.assertEqual([body["pack_args"] for kind, body in self.fight.events if kind == "gs2c_call_scene"],
                         [(9999, 403210036), (9999, 9999, 403210032, 1)])
        self.fight.events.clear()
        self.combat._rig_push_combo_amount(1050)
        self.assertEqual([body["pack_args"] for kind, body in self.fight.events if kind == "gs2c_call_scene"],
                         [(9999, 403210036), (9999, 9999, 403210032, 1), (9999, 9999, 102102702, 1), (9999, 9999, 1027428, 1)])

    # A magic's start and end make a hit; damage and healing are tallied for heroes, and hits on heroes are counted.
    def test_tally_damage(self):
        actions = [
            {"type": 1, "magic": {"uuid": 2, "target_uuid": 1, "hp": 100, "magic_id": 7}},
            {"type": 2, "magic": {"hp": 60}},
            {"type": 1, "magic": {"uuid": 1, "target_uuid": 3, "hp": 90, "magic_id": 8}},
            {"type": 2, "magic": {"hp": 70}},
            {"type": 1, "magic": {"uuid": 2, "target_uuid": 1, "hp": 50, "magic_id": 9}},
            {"type": 2, "magic": {"hp": 80}},
        ]
        self.combat._tally_magic_action_damage(actions)
        self.assertEqual(self.fight._damage_tally, {1: {1: 40.0, 3: 20.0, 2: 30}})
        self.assertEqual(self.fight._hero_hit_magics, {7: 1})
        self.assertEqual(self.fight._magic_damage_count, 3)
        self.assertEqual(self.fight._hero_hp, {1: 80})
        self.assertEqual(self.fight.trained, [(1, 20)])
        self.assertTrue(self.fight.tome._curse_ring_fight_damaged)
        self.assertEqual(self.fight.flushed, 1)
        self.assertEqual(self.fight._last_damager, {1: 2, 3: 1})

    # Nothing happens without actions, and a hit without hit points is not counted.
    def test_tally_nothing(self):
        self.combat._tally_magic_action_damage([])
        self.assertEqual(self.fight.flushed, 0)
        self.combat._tally_magic_action_damage([{"type": 1, "magic": {"uuid": 2, "target_uuid": 1}}, {"type": 2, "magic": {"hp": 5}}])
        self.assertEqual(self.fight._magic_damage_count, 0)

    # A unit's death status is recorded, and the combo burst's start and end drive the link.
    def test_tally_deaths_and_bursts(self):
        self.combat._tally_magic_action_damage([{"type": 25, "magic": {"uuid": 3, "npc_status": 5}}])
        self.assertEqual(self.fight.defeated, [(3, "magic_action")])
        self.combat._tally_magic_action_damage([
            {"type": 1, "magic": {"uuid": 1, "target_uuid": 1, "magic_id": 1999254}}, {"type": 15, "magic": {"magic_id": 1999254}}])
        self.assertEqual(self.combat._link.bursts, ["start", "end"])

    # The damage record lists, per hero, each non-zero kind of damage by the hero's character.
    def test_damage_record(self):
        self.fight._damage_tally = {1: {3: 50.0, 1: 0.0, 2: 7}, 9: {3: 5.0}}
        self.assertEqual(self.combat._build_damage_record(), [
            {"type": 3, "character_id": 11, "value": 50.0}, {"type": 2, "character_id": 11, "value": 7.0}])

    # A reported magic damage is answered and tallied from the hero's side and the enemy's.
    def test_magic_damage(self):
        self.combat._on_magic_damage(request({"uuid": 1, "target_uuid": 5, "orig_hp": 10.0, "cur_hp": 4.0}))
        self.combat._on_magic_damage(request({"uuid": 5, "target_uuid": 1, "orig_hp": 9.0, "cur_hp": 3.0, "magic_id": 22}))
        self.combat._on_magic_damage(request({"uuid": 5, "target_uuid": 1, "orig_hp": 3.0, "cur_hp": 5.0}))
        self.assertEqual(self.fight._damage_tally, {1: {3: 6.0, 1: 6.0, 2: 2.0}})
        self.assertEqual(self.fight._hero_hit_magics, {22: 1})
        self.assertEqual(self.fight.replies[0], ("c2gs_x", 5, {"errcode": 0}, 7))
        self.assertEqual(len(self.fight.replies), 3)

    # A magic action report is answered, credited and tallied; dodge noise is not logged and a linear stage counts its magics.
    def test_report_magic_action(self):
        self.fight.current_point_id = 6
        actions = [{"type": 1, "magic": {"uuid": 2, "target_uuid": 1, "magic_id": 41, "hp": 5}}]
        self.combat._on_report_magic_action(request({"magic_action_list": actions}))
        self.assertEqual(self.fight._linear_magic_hist, {41: 1})
        self.fight.tome._credit_light_dust_markers.assert_called_once_with(actions)
        self.assertTrue(any("c2gs_report_magic_action: type=1" in line for line in self.fight.lines()))
        self.fight.events.clear()
        self.combat._on_report_magic_action(request({"magic_action_list": [{"type": 1, "magic": {"magic_id": 99}}]}))
        self.assertFalse(any("type=1" in line for line in self.fight.lines()))
        self.combat._on_report_magic_action(request({}))
        self.assertIn("empty/undecoded", self.fight.lines()[-1])
        self.assertEqual(len(self.fight.replies), 3)

    # A hero death is recorded once, listed for the Tome, and the first one on a material stage tells the gate.
    def test_hero_death(self):
        self.fight.gate = types.SimpleNamespace(materials=mock.Mock())
        self.fight.current_point_id = 5
        self.combat._record_hero_death(1, "test")
        self.combat._record_hero_death(1, "test")
        self.assertEqual(self.fight._died_hero_uuids, {1})
        self.assertEqual(self.fight.tome._curse_ring_dead_heroes, {1})
        self.fight.gate.materials.hero_died.assert_called_once_with(5)
        self.combat._record_hero_death(8, "test")
        self.assertEqual(self.fight.defeated, [(8, "test")])

    # Without a gate session the death is only logged.
    def test_hero_death_without_gate(self):
        self.fight.current_point_id = 5
        self.combat._record_hero_death(1, "test")
        self.assertIn("no live gate session", self.fight.lines()[-1])

    # Reviving heroes frees them for the Tome, counts a revive of the dead, and counts at least one revive.
    def test_revived(self):
        self.fight._died_hero_uuids.add(1)
        self.fight.tome._curse_ring_dead_heroes.update({1, 2})
        self.combat.note_heroes_revived([1])
        self.combat.note_heroes_revived([])
        self.assertEqual(self.fight._revived_hero_uuids, {1})
        self.assertEqual(self.fight.tome._curse_ring_dead_heroes, {2})
        self.assertEqual(self.fight._revive_cnt, 2)

    # An enemy killed by an NPC of a counted kind earns the achievement; an unknown kind is logged once.
    def test_enemy_killed(self):
        self.fight._npc_info = {10: ("boss", 0, 2), 11: ("mob", 4, 1), 12: ("mob", None, 1)}
        self.fight._last_damager = {10: 11}
        self.combat._note_enemy_killed(10)
        self.fight.tome._tome_achievement.assert_called_once_with("kills_by_kind_4", {1078})
        self.fight._last_damager = {10: 12}
        self.combat._note_enemy_killed(10)
        self.combat._note_enemy_killed(10)
        self.assertEqual(len([line for line in self.fight.lines() if "DIAG" in line]), 1)
        self.fight._last_damager = {10: 1}
        self.combat._note_enemy_killed(10)
        self.combat._note_enemy_killed(404)
        self.assertEqual(self.fight.tome._tome_achievement.call_count, 1)

    # The weekly score uses the average share of health left; a hero that was never hit counts as whole.
    def test_weekly_hp_ratio(self):
        self.assertEqual(self.combat._weekly_hp_ratio(), 1.0)
        self.fight._hero_uuid_to_buddy_id = {1: 11, 2: 12}
        self.fight._weekly_hp_max = {1: 100, 2: 200}
        self.fight._hero_hp = {1: 50}
        self.assertEqual(self.combat._weekly_hp_ratio(), 0.75)


# The mode buffs' behaviour.
class ModeBuffsTest(unittest.TestCase):
    # Starts a hero combat with two heroes on a fresh fight.
    def setUp(self):
        self.fight = FakeFight()
        self.fight._hero_uuid_to_buddy_id = {1: 11, 2: 12}
        self.combat = fight_combat.HeroCombat(self.fight)

    # The pack arguments of the scene calls sent.
    def packed(self):
        return [body["pack_args"] for kind, body in self.fight.events if kind == "gs2c_call_scene"]

    # Potential limits only exist for a Brute Force stage of a logged in account.
    def test_potentials(self):
        self.assertIsNone(self.combat._run_potentials())
        self.fight.current_point_id = 8
        self.assertEqual(self.combat._run_potentials(), ("limits", "a"))
        self.fight.account_id = None
        self.assertIsNone(self.combat._run_potentials())

    # The minesweeper skills are cast on every hero, and a missing gate skips them.
    def test_minesweeper(self):
        self.combat._apply_minesweeper_buffs()
        self.assertIn("no live gate session", self.fight.lines()[-1])
        self.fight.gate = types.SimpleNamespace(minesweeper=types.SimpleNamespace(battle_skills=lambda: [(50, 2)]))
        self.combat._apply_minesweeper_buffs()
        self.assertEqual(self.packed(), [(1, 1, 50, 2), (2, 2, 50, 2)])

    # The endless entry buffs cast the picked magics on every hero and push the picked battle buffs.
    def test_infinite_buffs(self):
        self.fight.current_point_id = 8
        self.combat._apply_infinite_entry_buffs()
        self.assertIn("no live gate session", self.fight.lines()[-1])
        picks = {3: {"buff_ids": [10], "battle_buff_ids": [20]}}
        self.fight.gate = types.SimpleNamespace(brute_force=types.SimpleNamespace(selected=picks))
        self.combat._apply_infinite_entry_buffs()
        self.assertEqual(self.packed(), [(1, 1, 10, 1), (2, 2, 10, 1)])
        listed = self.fight.first("gs2c_battle_buff_list")["buff_list"]
        self.assertEqual([(row["id"], row["uuid"]) for row in listed], [(20, 900020)])
        self.fight.events.clear()
        picks.clear()
        self.combat._apply_infinite_entry_buffs()
        self.assertEqual(self.fight.sent(), [])
        self.assertIn("no picks", self.fight.lines()[-1])

    # The Tome buff row of a drop pool is found by its drop id.
    def test_pool_buff_row(self):
        self.assertEqual(self.combat._pool_buff_row(5), 1)
        self.assertIsNone(self.combat._pool_buff_row(6))

    # A weekly stage pushes its battle buffs; a stage without any pushes nothing.
    def test_weekly_buffs(self):
        self.combat._weekly_push_stage_buffs()
        self.assertEqual(self.fight.sent(), [])
        self.fight.current_point_id = 9
        self.combat._weekly_push_stage_buffs()
        self.assertEqual(self.fight.first("gs2c_battle_buff_list")["buff_list"][0]["uuid"], 900007)


if __name__ == "__main__":
    unittest.main()
