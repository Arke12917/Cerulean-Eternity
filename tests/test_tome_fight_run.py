# Tests of one fight's Tome of Fate run (features/tome_of_fate/fight_run and its parts), with a made-up fight and made-up tables.

import types
import unittest
from unittest import mock

import support

# The made-up tables of the ornaments the tests place: 10 and 11 share the main buff 100, 12 has its own and 13 can be used twice.
ORNAMENTS = {10: {"MainBuff": 100}, 11: {"MainBuff": 100}, 12: {"MainBuff": 101}, 13: {"MainBuff": 102, "BuffCount": 2}}
# The made-up ornament buffs: those of the ornaments above, and 103 to 105 for the borrow limit and the level caps.
BUFFS = {100: {"Type": 18, "Arg": [500]}, 101: {"Type": 35, "Arg": [20]}, 102: {"Type": 5, "Arg": []},
         103: {"Type": 61, "Arg": [0, 50]}, 104: {"Type": 6, "Arg": [2]}, 105: {"Type": 62, "Arg": [1]}}
DEBUFFS = {1: {"Id": 1, "Group": 1, "Weight": 1}}    # the only debuff there is
# The made-up fight tables of the Tome.
FIGHT_DATA = support.stub(
    "features.tome_of_fate.fight_data", ORNAMENTS=ORNAMENTS, ORNAMENT_BUFFS=BUFFS, ORNAMENT_SLOTS=3, DEBUFFS=DEBUFFS,
    SCEPTER_EXTRA_HARMFUL=set(), DEBUFF_LIMIT=3, DEBUFF_GROUPS={"MaxLevelBuffId": 99, "MaxValue": [5, 9]}, MAIN_SCHOOL=1, SUB_SCHOOL=2, PHRASES={
        1: {"Sect": 7}, 2: {"Sect": 8}})
# The made-up shared Tome tables: its Light Dust item and stages.
DATA = support.stub("features.tome_of_fate.data", LIGHT_DUST_ITEM=500001, STAGES={1: {}}, BLESSINGS={})
# The stand-in storage, which holds a saved run for every account.
STATE_STORE = support.stub("state_store", get_curse_bless_unlocked=lambda account: [],
                           get_curse_ring_run_snapshot=lambda account: {"episode_id": 1})    # the saved run of every account
# What the real modules are replaced with.
STUBS = {
    "features.tome_of_fate.fight_data": FIGHT_DATA, "features.tome_of_fate.data": DATA,
    "features.tome_of_fate.offers": support.stub("features.tome_of_fate.offers"),
    "features.tome_of_fate.run_data": support.stub("features.tome_of_fate.run_data"),
    "features.tome_of_fate.snapshot": support.stub("features.tome_of_fate.snapshot"),
    "features.combat_energy.data": support.stub("features.combat_energy.data"),
    "features.achievements.rules": support.stub("features.achievements.rules", bump=mock.Mock()),
    "test_rig": support.stub("test_rig"), "core.seri": support.stub("core.seri", pack=lambda *args: args),
    "state_store": STATE_STORE,
}
PARTS = ["cards", "ornaments", "phrases", "dust", "save", "run"]    # the modules of the run
# The modules of the run in full, which are forgotten around the import.
MODULES = ["features.tome_of_fate.fight_" + part for part in PARTS]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    run_module = support.import_with("features.tome_of_fate.fight_run", STUBS)    # the module under test
support.forget(*MODULES)


# A light dust amount that records what it was set to.
class FakeLightDust:
    # Starts holding `amount`.
    def __init__(self, amount):
        self.amount = amount    # the amount held

    # Holds `value`, as the real one does.
    def set(self, value, notify=True):
        self.amount = value


# A made-up fight session: it records what is sent and has a gate session holding some Light Dust.
class FakeFight(support.RecordingPlayer):
    # Starts in Tome stage 1 with a hero and a gate session.
    def __init__(self):
        super().__init__("a")
        self.current_point_id = 1    # the stage the fight is in
        self.hero_uuid = 5    # the controlled hero
        self._hero_uuid_to_buddy_id = {5: 1001}    # the character of each hero
        self.gate = types.SimpleNamespace(light_dust=FakeLightDust(0), tome_course=mock.Mock())    # the gate session

    # The made-up gate session.
    def _gate_session(self):
        return self.gate


# The run's behaviour.
class TomeRunTest(unittest.TestCase):
    # Starts a run of a fresh fight, with the ornaments of BUFFS in slots 1 and 2 where `slots` says.
    def run_of(self, *slots):
        fight = FakeFight()
        tome = run_module.TomeFight(fight)
        for place, ornament in enumerate(slots):
            tome._curse_ring_ornament_slots[place] = ornament
        return fight, tome

    # The run registers the messages of the cards, loadout and shops.
    def test_register(self):
        router = mock.Mock()
        run_module.TomeFight(FakeFight()).register(router)
        names = [call.args[0] for call in router.add.call_args_list]
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("c2gs_curse_select_equation", names)
        self.assertIn("c2gs_curse_buy_shop_good", names)
        self.assertIn("c2gs_inlaid_ornaments", names)

    # A new run starts on the first floor with nothing gained, no cards, no drops, empty ornament slots and nothing restored.
    def test_new_run_state(self):
        _fight, tome = self.run_of()
        self.assertEqual((tome._curse_ring_floor_idx, tome._curse_ring_value, tome._curse_ring_debuffs), (1, 0, []))
        self.assertEqual(tome._curse_run_stats, {"dust": 0, "ornaments": 0})
        self.assertEqual((tome._curse_ring_card_events, tome._curse_ring_card_shop, tome._curse_ring_accepted_tasks), ({}, {}, {}))
        self.assertEqual((tome._curse_ring_pending_drops, tome._curse_ring_pending_inlay, tome._curse_ring_next_drop_uuid), ({}, {}, 1))
        self.assertEqual(tome._curse_ring_ornament_slots, [None] * len(tome._curse_ring_ornament_slots))
        self.assertEqual((tome._curse_ring_stage_level, tome._curse_ring_stage_skill, tome._curse_ring_leaders_cleared), (1, None, set()))
        self.assertEqual((tome._curse_restore_done, tome._curse_restored, tome._curse_link_restore), (False, False, None))
        self.assertEqual((tome._ult_refresh_pending, tome._ult_refresh_due_at), (set(), None))

    # The made-up phrases of the reforge tests: 1, 2 and 3 are school 7 of quality 1 and 4 is school 8.
    # Phrase 2 reaches grade 2 only.
    PHRASE_TABLE = {1: {"Sect": 7, "Quality": 1}, 2: {"Sect": 7, "Quality": 1, "MaxGrade": 2}, 3: {"Sect": 7, "Quality": 1},
                    4: {"Sect": 8, "Quality": 1}}
    # The made-up phrase pool 10, from which phrases of schools 7 and 8 of quality 1 can come.
    PHRASE_POOLS = {10: {"SectWeigh": [[7, 1], [8, 1]], "QualityWeigh": [[1, 1]]}}
    # The made-up upgrade rows: grade 3 of phrase 1 casts the magic 55, which a reforge aborts.
    PHRASE_STEPS = {1: [{"Grade": 3, "magic": 55}]}

    # Starts a run that owns phrase 1 at grade 3 in stage 1, which allows `limit` reforges from the pool 10.
    # The phrase tables are put in place for the test.
    def reforge_run(self, limit=2, drops=(10,)):
        fight, tome = self.run_of()
        tome._curse_ring_owned_abilities = {1: 3}
        fight.gate.tome_saves = mock.Mock()
        fight.gate.tome_run = types.SimpleNamespace(state=types.SimpleNamespace(quick="Q"))
        patches = [mock.patch.dict(DATA.STAGES, {1: {"remodeling_count": limit, "refresh_ability_drop_ids": list(drops)}}),
                   mock.patch.object(FIGHT_DATA, "PHRASES", self.PHRASE_TABLE),
                   mock.patch.object(FIGHT_DATA, "PHRASE_DROPS", self.PHRASE_POOLS, create=True),
                   mock.patch.object(FIGHT_DATA, "PHRASE_UPGRADES", self.PHRASE_STEPS, create=True)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        tome._direct_grant_phrase = mock.Mock()
        tome._curse_save_snapshot = mock.Mock()
        return fight, tome

    # A reforge of nothing, of a phrase twice, of a phrase not owned or in a stage with no data changes nothing.
    def test_reforge_refuses_bad_requests(self):
        fight, tome = self.reforge_run()
        self.assertEqual([tome._curse_reforge([]), tome._curse_reforge([1, 1]), tome._curse_reforge([9])], [1, 1, 1])
        fight.current_point_id = 99
        self.assertEqual(tome._curse_reforge([1]), 1)
        self.assertEqual((tome._curse_ring_owned_abilities, tome._curse_ring_remodel_used), ({1: 3}, 0))
        tome._direct_grant_phrase.assert_not_called()

    # A reforge past the stage's limit is refused and logged.
    def test_reforge_limit(self):
        fight, tome = self.reforge_run(limit=0)
        self.assertEqual(tome._curse_reforge([1]), 2)
        self.assertIn("CURSE_RING reforge refused: 0 used of 0, asked 1", fight.lines()[-1])
        self.assertEqual(tome._curse_ring_remodel_used, 0)

    # A quality with no pool, or a pool with no other phrase of the school, is refused and logged.
    def test_reforge_without_pool_or_candidate(self):
        fight, tome = self.reforge_run(drops=())
        self.assertEqual(tome._curse_reforge([1]), 1)
        self.assertIn("reforge of 1: no phrase pool for quality 1 (drops [])", fight.lines()[-1])
        fight, tome = self.reforge_run()
        tome._curse_ring_owned_abilities = {1: 3, 2: 1, 3: 1}
        self.assertEqual(tome._curse_reforge([1]), 1)
        self.assertIn("reforge of 1: no other phrase of school 7 in the quality 1 pool", fight.lines()[-1])
        tome._direct_grant_phrase.assert_not_called()

    # A reforge swaps the phrase for another of its school, keeps the grade up to the new one's maximum and saves it.
    def test_reforge_swaps_the_phrase(self):
        fight, tome = self.reforge_run()
        with mock.patch("random.choice", side_effect=lambda options: options[0]):
            self.assertEqual(tome._curse_reforge([1]), 0)
        self.assertEqual(tome._curse_ring_owned_abilities, {})
        tome._direct_grant_phrase.assert_called_once_with(2, 2, "reforge")
        self.assertEqual(fight.first("gs2c_call_scene"), {"method": "abort_magic_by_id", "pack_args": (5, 55)})
        fight.gate.tome_saves.reforge.assert_called_once_with("Q", 1, 2, 2)
        self.assertEqual(tome._curse_ring_remodel_used, 1)
        tome._curse_save_snapshot.assert_called_once_with("reforge")
        self.assertIn("CURSE_RING reforge: phrase 1 (grade 3) -> 2 (grade 2)", fight.lines()[-1])

    # A failing abort or save is logged and the reforge goes on, and with no gate session nothing is saved.
    def test_reforge_failures_are_logged(self):
        fight, tome = self.reforge_run()
        fight.push = mock.Mock(side_effect=RuntimeError("push"))
        fight.gate.tome_saves.reforge.side_effect = RuntimeError("save")
        with mock.patch("random.choice", side_effect=lambda options: options[0]):
            self.assertEqual(tome._curse_reforge([1]), 0)
        lines = fight.lines()
        self.assertTrue(any("reforge abort magic=55 hero=5 failed: push" in line for line in lines))
        self.assertTrue(any("reforge save rewrite failed: save" in line for line in lines))
        fight, tome = self.reforge_run()
        fight.gate = None
        with mock.patch("random.choice", side_effect=lambda options: options[0]):
            self.assertEqual(tome._curse_reforge([1]), 0)

    # Only placed, unbroken ornaments give their buffs' arguments.
    def test_owned_buffs(self):
        _fight, tome = self.run_of(10, 12, 11)
        self.assertEqual(tome._owned_buff_args(18), [[500], [500]])
        self.assertEqual(tome._owned_buff_slots(35), [(2, [20])])
        tome._curse_ring_broken_slots.add(1)
        self.assertEqual(tome._owned_buff_slots(18), [(3, [500])])

    # The item discount counts each distinct main buff once.
    def test_coin_discount(self):
        _fight, tome = self.run_of(10, 11, 12)
        self.assertAlmostEqual(tome._coin_discount(), 500 / 10000 + 20 / 100)

    # Light Dust can be borrowed down to the limit the type 61 buffs give, and no further.
    def test_light_dust_borrow_limit(self):
        BUFFS[106] = {"Type": 61, "Arg": [0, 50]}
        ORNAMENTS[14] = {"MainBuff": 106}
        fight, tome = self.run_of(14)
        self.assertEqual(tome._light_dust_spendable(), 50)
        tome._light_dust_set(-200)
        self.assertEqual(fight.gate.light_dust.amount, -50)
        self.assertEqual(fight.first("gs2c_virtual_res_update"), {"id": 500001, "count": -50, "source": 0})

    # Spending takes the held amount down; with no gate session nothing is set.
    def test_light_dust_spend(self):
        fight, tome = self.run_of()
        fight.gate.light_dust.amount = 30
        tome._spend_light_dust(10)
        self.assertEqual(fight.gate.light_dust.amount, 20)
        fight._gate_session = lambda: None
        tome._light_dust_set(99)
        self.assertEqual(tome._light_dust(), 0)

    # Lost Value over a level's cap turns into a debuff and pays the cap; below zero it takes a debuff back.
    def test_settle_debuffs(self):
        fight, tome = self.run_of()
        tome._curse_ring_value = 7
        tome._curse_ring_settle_debuffs()
        self.assertEqual((tome._curse_ring_debuffs, tome._curse_ring_value), ([1], 2))
        tome._curse_ring_value = -3
        tome._curse_ring_settle_debuffs()
        self.assertEqual((tome._curse_ring_debuffs, tome._curse_ring_value), ([], 2))

    # The caps grow with type 6 buffs and shrink with type 62 ones, and are at least 1.
    def test_level_caps(self):
        ORNAMENTS[15], ORNAMENTS[16] = {"MainBuff": 104}, {"MainBuff": 105}
        _fight, tome = self.run_of(15, 16)
        self.assertEqual(tome._lv_caps(), [6, 10])

    # An ornament goes to the first free slot; with none free it is sent as a drop for the player to place.
    def test_place_ornament(self):
        fight, tome = self.run_of(None, 12)
        self.assertEqual(tome._place_ornament(10, "test"), 1)
        self.assertEqual(tome._curse_ring_ornament_slots, [10, 12, None])
        self.assertEqual(tome._place_ornament(11, "test"), 3)
        self.assertIsNone(tome._place_ornament(12, "test"))
        self.assertEqual(len(tome._curse_ring_pending_inlay), 1)
        self.assertIn("gs2c_battle_drop_list", fight.sent())

    # A limited-use ornament loses a use each time and breaks when none is left.
    def test_ornament_uses(self):
        fight, tome = self.run_of(13)
        self.assertEqual(tome._ornament_uses_left(1), 2)
        tome._spend_ornament_use(1)
        self.assertEqual(tome._ornament_uses_left(1), 1)
        tome._spend_ornament_use(1)
        self.assertIn(1, tome._curse_ring_broken_slots)
        self.assertIn("gs2c_update_ornaments_pos_data", fight.sent())

    # An ornament without a use count has no uses to spend.
    def test_unlimited_ornament(self):
        _fight, tome = self.run_of(10)
        self.assertIsNone(tome._ornament_uses_left(1))
        self.assertEqual(tome._ornament_buff_source(1), "curse_ring")

    # The schools are listed with the stage's own first, as the main one.
    def test_sect_module(self):
        _fight, tome = self.run_of()
        tome._curse_ring_owned_abilities = {1: 1, 2: 3}
        tome._curse_ring_sect_order = [7, 8]
        tome._curse_ring_stage_school = 8
        self.assertEqual(tome._build_sect_module(), [
            {"sect_id": 8, "sect_type": 1, "sect_ability": [{"ability_id": 2, "ability_grade": 3}]},
            {"sect_id": 7, "sect_type": 2, "sect_ability": [{"ability_id": 1, "ability_grade": 1}]}])

    # A run is resumable only in a Tome stage with an unsettled run that has a saved snapshot of this stage.
    def test_resumable(self):
        fight, tome = self.run_of()
        self.assertTrue(tome._curse_run_resumable())
        tome._curse_ring_run_settled = True
        self.assertFalse(tome._curse_run_resumable())
        tome._curse_ring_run_settled = False
        fight.current_point_id = 2
        self.assertFalse(tome._curse_run_resumable())


if __name__ == "__main__":
    unittest.main()
