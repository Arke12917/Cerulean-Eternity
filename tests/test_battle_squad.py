# Tests of the squad of a fight (features/battle_team/fight_roster, fight_skills and fight_appoint).

import types
import unittest
from unittest import mock

import support

# The made-up squad data: skills and outfits of buddy 20 and the starter outfit.
SQUAD_DATA = support.stub(
    "features.battle_team.data", OUTFITS={77: 5}, STARTER_OUTFIT=1, BUTTON_SKILLS={20: [201, 202], 77: [771]}, SKILL_EFFECTS={77: [772]},
    BATTLE_SKILLS={10: [3, 1], 20: [2, 1]})


# The made-up squad builders, which record how they were asked.
class FakeSquad:
    # Starts with nothing asked and no trial presets.
    def __init__(self):
        self.asked = []    # what was asked, as (builder, arguments)
        self.trial = None    # what trial_stats answers
        self.fail = False    # whether squad_body fails

    # The stats of an own hero.
    def own_stats(self, account, buddy, limits):
        self.asked.append(("own", account, buddy, limits))
        return {"lv": 5}

    # The preset stats of a trial hero, or None.
    def trial_stats(self, buddy, **keywords):
        self.asked.append(("trial", buddy, keywords))
        return dict(self.trial) if self.trial else None

    # The squad's message body: two heroes, hero 1 on slot 1 and hero 2002 on slot 2.
    def squad_body(self, **keywords):
        self.asked.append(("body", keywords))
        if self.fail:
            raise KeyError("x")
        return {"main_pos": 1, "hero_list": [{"pos": 1, "uuid": 1, "data": {"id": 10}}, {"pos": 2, "uuid": 2002, "data": {"id": 20}}]}

    # The outfit worn by a hero.
    def worn_outfit(self, account, buddy):
        return 9

    # The weapon outfit worn by a hero.
    def worn_weapon_outfit(self, account, buddy):
        return 8


SQUAD = FakeSquad()    # the made-up squad builders
CHAPTER1_HERO = {"answer": None, "asked": []}    # what chapter 1's sub hero rule answers, and how it was asked


# The made-up chapter 1 sub hero rule: answers the prepared answer and records the stage and floor it was asked for.
def chapter1_sub_hero(point_id, floor_idx):
    CHAPTER1_HERO["asked"].append((point_id, floor_idx))
    return CHAPTER1_HERO["answer"]


# The made-up modules the squad classes import.
STUBS = {
    "features.battle_team.data": SQUAD_DATA,
    "features.battle_team.heroes": support.stub(
        "features.battle_team.heroes", own_stats=SQUAD.own_stats, trial_stats=SQUAD.trial_stats, squad_body=SQUAD.squad_body,
        worn_outfit=SQUAD.worn_outfit, worn_weapon_outfit=SQUAD.worn_weapon_outfit),
    "features.battle_team.story_heroes": support.stub(
        "features.battle_team.story_heroes", CHAPTER3_SUB_HEROES={2: (3, 77)}, chapter1_sub_hero=chapter1_sub_hero),
    "features.story_data.chapter3": support.stub(
        "features.story_data.chapter3", STORY=types.SimpleNamespace(node_floors={4: {"floor_idx": 2}}, point_id=6)),
    "features.fight_rooms.data": support.stub("features.fight_rooms.data", CHAPTER3_FILE={"point_id": 6}),
    "features.combat_energy.data": support.stub("features.combat_energy.data", GOD_UUID=9999),
    "features.tome_of_fate.run_data": support.stub("features.tome_of_fate.run_data", SECT_SKILLS={1: 555}),
    "core.seri": support.stub("core.seri", pack=lambda *args: args),
}
# The modules of the squad classes, which are forgotten around the import.
MODULES = ["features.battle_team.fight_roster", "features.battle_team.fight_skills", "features.battle_team.fight_appoint"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_roster = support.import_with("features.battle_team.fight_roster", STUBS)    # the module under test
support.forget(*MODULES)


# A made-up fight session holding the squad state.
class FakeFight(support.RecordingPlayer):
    # Starts on stage 3 with hero 1 on slot 1 and teammate 2002 on slot 2, in a team of buddies 10 and 20.
    def __init__(self):
        super().__init__("a")
        self.current_point_id = 3    # the stage
        self.hero_uuid = 1    # the hero
        self.fight_team = {"main_pos": 1, "buddys": [{"pos": 1, "buddy_id": 10}, {"pos": 2, "buddy_id": 20}]}    # the picked team
        self._story_point_id = 4    # the story stage
        self._story_floor_num = 5    # the story floor
        self._buddy_teach_floor_idx = 6    # the tutorial floor
        self._ch3_node_id = None    # the chapter 3 node
        self._ch3_sub_hero_joined = set()    # the slots a sub hero joined
        self._hero_uuid_to_buddy_id = {}    # the heroes by uuid
        self._left_slots = {}    # the heroes that left, by slot
        self._active_hero_uuid = None    # the hero the player controls
        self._appoint_char_done = False    # whether the appointed hero was handled in this scene load
        self._appoint_rejoin_wait = None    # the rejoin held back
        self._friendly_npcs = {}    # the friendly units
        self._god_npc_synced = False    # whether the God NPC was synced
        self.combat = types.SimpleNamespace(_run_potentials=lambda: "limits")    # the hero combat
        self.tome = types.SimpleNamespace(
            _curse_ring_stage_skill=None, _curse_ring_stage_school=None, _curse_ring_stage_level=0,
            _build_sect_module=lambda: {"sect": 1})    # the Tome state
        self.scene_sync = mock.Mock()    # the scene sync
        self.machine = None    # the side story machine

    # The stage machine, which is this made-up session itself, as it answers the calls.
    @property
    def stage_machine(self):
        return self

    # The side story machine.
    def _ss_machine(self):
        return self.machine


# The squad roster's behaviour.
class RosterTest(unittest.TestCase):
    # Starts a roster on a fresh fight.
    def setUp(self):
        SQUAD.asked.clear()
        SQUAD.trial = None
        SQUAD.fail = False
        CHAPTER1_HERO.update(answer=None, asked=[])
        self.fight = FakeFight()
        self.roster = fight_roster.TeamRoster(self.fight)

    # The names of the messages sent.
    def sent(self):
        return self.fight.sent()

    # Builds the squad on the roster.
    def built(self):
        self.roster._push_create_battle_team()
        self.fight.events.clear()

    # The own hero's stats are asked with the run's potential limits, the trial hero's with the stage the fight is on.
    def test_stat_fields(self):
        self.assertEqual(self.roster._hero_stat_fields(10), {"lv": 5})
        self.assertEqual(SQUAD.asked[-1], ("own", "a", 10, "limits"))
        self.roster._trial_hero_data_fields(20)
        self.assertEqual(SQUAD.asked[-1], ("trial", 20, dict(point_id=3, story_point_id=4, story_floor_num=5, buddy_teach_floor_idx=6)))

    # Building the squad remembers its heroes and sends it, unless the gate sent it already.
    def test_create_team(self):
        self.roster._push_create_battle_team()
        self.assertEqual(self.sent(), ["gs2c_create_battle_team"])
        self.assertEqual(self.roster.team_buddy_ids, [10, 20])
        self.assertEqual(self.fight._hero_uuid_to_buddy_id, {1: 10, 2002: 20})
        self.assertEqual(sorted(self.roster._team_heroes_by_pos), [1, 2])
        self.assertEqual(self.fight._left_slots, {})
        self.fight.events.clear()
        self.fight._team_pushed_by_gate = True
        self.roster._push_create_battle_team()
        self.assertEqual(self.sent(), [])
        self.assertIn("bookkeeping only", self.fight.lines()[-1])

    # A squad that cannot be built is logged and leaves no buddies.
    def test_create_team_fails(self):
        SQUAD.fail = True
        self.roster._push_create_battle_team()
        self.assertIn("create_battle_team failed", self.fight.lines()[-1])
        self.assertEqual(self.roster.team_buddy_ids, [])

    # The scripted sub hero of a chapter 3 floor comes from its table, and a side story's from its machine.
    def test_sub_hero_cfg(self):
        self.assertIsNone(self.roster._sub_hero_cfg())
        self.fight.machine = types.SimpleNamespace(sub_hero=lambda: (4, 20, 8, 1))
        self.assertEqual(self.roster._sub_hero_cfg(), (4, 20, 8, 1))
        self.fight._ch3_node_id = 4
        self.assertEqual(self.roster._sub_hero_cfg(), (3, 77, 6, 2))
        self.fight._ch3_node_id = 99
        self.assertIsNone(self.roster._sub_hero_cfg())

    # Without a chapter 3 node or a machine the floor's scripted sub hero is chapter 1's, asked for the story stage and floor of the fight.
    def test_sub_hero_cfg_chapter1(self):
        CHAPTER1_HERO["answer"] = (3, 77, 4, 5)
        self.assertEqual(self.roster._sub_hero_cfg(), (3, 77, 4, 5))
        self.assertEqual(CHAPTER1_HERO["asked"], [(4, 5)])
        self.fight.machine = types.SimpleNamespace(sub_hero=lambda: None)
        self.assertIsNone(self.roster._sub_hero_cfg())

    # A sub hero never joins a slot the lineup already filled (stages 1-8 and 1-9 lock Ninsar in place 3, yet the intro sends her join),
    # and joins a slot whose hero left.
    def test_sub_hero_join_slot_filled(self):
        self.built()
        CHAPTER1_HERO["answer"] = (2, 77, 4, 5)
        self.roster._push_ch3_sub_hero_join(2)
        self.assertEqual(self.sent(), [])
        self.assertIn("already holds a hero", self.fight.lines()[-1])
        self.fight._left_slots = {2: object()}
        self.roster._push_ch3_sub_hero_join(2)
        self.assertEqual(self.sent(), ["gs2c_replace_battle_team", "gs2c_battle_skill"])

    # A sub hero joins its slot once, with its own stats when no preset exists, and the squad's skills are sent again.
    def test_sub_hero_join(self):
        self.built()
        self.roster._push_ch3_sub_hero_join(3)
        self.assertIn("no scripted sub-hero", self.fight.lines()[-1])
        self.fight._ch3_node_id = 4
        self.roster._push_ch3_sub_hero_join(0)
        body = self.fight.first("gs2c_replace_battle_team")
        self.assertEqual((body["replace_id"], body["hero"]["pos"], body["replace_type"], body["hero"]["data"]["fashion"]), (2003, 3, 1, 5))
        self.assertEqual(body["hero"]["data"]["skill_data"], [{"id": 771, "lv": 1}, {"id": 772, "lv": 1}])
        self.assertEqual(self.fight._hero_uuid_to_buddy_id[2003], 77)
        self.assertEqual(self.roster.team_buddy_ids, [10, 20, 77])
        self.assertEqual(self.fight._ch3_sub_hero_joined, {3})
        self.assertIn("gs2c_battle_skill", self.sent())
        self.fight.events.clear()
        self.roster._push_ch3_sub_hero_join(0)
        self.assertEqual(self.sent(), [])
        self.assertIn("already pushed", self.fight.lines()[-1])

    # A trial preset gives the sub hero its stats and skill level.
    def test_sub_hero_join_with_preset(self):
        self.built()
        self.fight._ch3_node_id = 4
        SQUAD.trial = {"power": 9, "_out_skill_lv": 3}
        self.roster._push_ch3_sub_hero_join(3)
        body = self.fight.first("gs2c_replace_battle_team")
        self.assertEqual(body["hero"]["data"]["skill_data"][0], {"id": 771, "lv": 3})
        self.assertIn("trial-preset", self.fight.lines()[-1])

    # A side story's sub hero only joins its reserved slot.
    def test_sub_hero_join_wrong_slot(self):
        self.built()
        self.fight.machine = types.SimpleNamespace(sub_hero=lambda: (4, 20, 8, 1))
        self.roster._push_ch3_sub_hero_join(2)
        self.assertEqual(self.sent(), [])
        self.assertIn("not the floor's reserved slot", self.fight.lines()[-1])

    # The controlled slot is the main one, or the slot of the teammate taken over.
    def test_controlled_pos(self):
        self.assertEqual(self.roster._controlled_pos(), 1)
        self.fight._active_hero_uuid = 2002
        self.assertEqual(self.roster._controlled_pos(), 2)
        self.fight._active_hero_uuid = 5000
        self.assertEqual(self.roster._controlled_pos(), 1)

    # A hero leaves the squad and the control moves; an empty slot, one already out and the last hero are refused.
    def test_hero_leave_and_rejoin(self):
        self.built()
        self.roster._push_team_hero_leave(5)
        self.roster._push_team_hero_leave(2)
        body = self.fight.first("gs2c_replace_battle_team")
        self.assertEqual((body["replace_id"], body["replace_type"], body["main_pos"]), (2002, 2, 1))
        self.assertEqual(self.roster.team_buddy_ids, [10])
        self.assertIn(2, self.fight._left_slots)
        self.roster._push_team_hero_leave(2)
        self.assertIn("already out", self.fight.lines()[-1])
        self.roster._push_team_hero_leave(1)
        self.assertIn("the only hero", self.fight.lines()[-1])
        self.fight.events.clear()
        self.roster._push_team_hero_rejoin(1)
        self.assertEqual(self.sent(), [])
        self.roster._push_team_hero_rejoin(2)
        self.assertEqual(self.roster.team_buddy_ids, [10, 20])
        self.assertEqual(self.fight._left_slots, {})
        self.assertEqual(self.sent(), ["gs2c_replace_battle_team", "gs2c_battle_skill"])

    # A team picked again replaces the fight's team and sends the squad and its skills anew.
    def test_repicked_team(self):
        self.roster._adopt_repicked_team({}, "x")
        self.assertEqual(self.sent(), [])
        team = {"id": 4, "main_pos": 2, "buddys": [{"pos": 2, "buddy_id": 20}]}
        self.fight._team_pushed_by_gate = True
        self.roster._adopt_repicked_team({"fight_team": team}, "x")
        self.assertIs(self.fight.fight_team, team)
        self.assertFalse(self.fight._team_pushed_by_gate)
        self.assertEqual(self.sent(), ["gs2c_create_battle_team", "gs2c_battle_skill"])


# The squad's skills behaviour.
class SkillsTest(unittest.TestCase):
    # Starts a roster on a fresh fight.
    def setUp(self):
        self.fight = FakeFight()
        self.roster = fight_roster.TeamRoster(self.fight)

    # The battle skills of the squad's buddies are sent once each, in order.
    def test_battle_skill(self):
        self.roster.team_buddy_ids = [10, 20]
        self.roster._push_battle_skill()
        self.assertEqual(self.fight.first("gs2c_battle_skill"), {"skill_list": [1, 2, 3], "select_list": []})

    # The simple skill messages carry their arguments.
    def test_simple_pushes(self):
        self.roster._push_enable_god_skill(True)
        self.roster._push_scene_skill(5, 2)
        self.roster._push_abort_god_magics([7, 8])
        self.assertEqual(self.fight.first("gs2c_scene_skill"), {"id": 5, "lv": 2})
        self.assertEqual([body["pack_args"] for kind, body in self.fight.events if kind == "gs2c_call_scene"],
                         [(True,), (9999, 7), (9999, 8)])

    # A Tome school's stage skill is granted, the God NPC is synced once, and an unknown school is only logged.
    def test_grant_stage_skill(self):
        self.roster._grant_stage_skill(9)
        self.assertEqual(self.fight.sent(), [])
        self.roster._grant_stage_skill(1)
        self.assertEqual((self.fight.tome._curse_ring_stage_skill, self.fight.tome._curse_ring_stage_level), (555, 1))
        self.fight.scene_sync._push_sync_scene_comm_info.assert_called_once_with(npc_uuid=9999, npc_id=555)
        self.assertEqual(self.fight.sent(), ["gs2c_update_sect_data", "gs2c_scene_skill", "gs2c_call_scene"])
        self.roster._grant_stage_skill(1)
        self.fight.scene_sync._push_sync_scene_comm_info.assert_called_once()


# The appointed hero's behaviour.
class AppointTest(unittest.TestCase):
    # Starts a roster whose player controls the teammate on slot 2.
    def setUp(self):
        self.fight = FakeFight()
        self.fight._active_hero_uuid = 2002
        self.roster = fight_roster.TeamRoster(self.fight)

    # The swap is done once, only for the main hero, and only when a teammate is controlled.
    def test_refused(self):
        self.roster._push_appoint_char("x")
        self.assertIn("bad hero_id", self.fight.lines()[-1])
        self.roster._push_appoint_char(20)
        self.assertTrue(self.fight._appoint_char_done)
        self.assertIn("not the MainPos hero", self.fight.lines()[-1])
        self.fight._appoint_char_done = False
        self.fight._active_hero_uuid = None
        self.roster._push_appoint_char(10)
        self.assertIn("no swap needed", self.fight.lines()[-1])
        self.fight.events.clear()
        self.roster._push_appoint_char(10)
        self.assertIn("already done", self.fight.lines()[-1])
        self.assertEqual(self.fight.sent(), [])

    # The teammate is sent out, then back in the background state at once when no companion NPC has to go first.
    def test_swap_with_rejoin(self):
        self.roster._push_appoint_char(10)
        replaced = [body for kind, body in self.fight.events if kind == "gs2c_replace_battle_team"]
        self.assertEqual([(b["replace_type"], b["hero"]["pos"]) for b in replaced], [(2, 2), (1, 2)])
        self.assertEqual(replaced[1]["hero"]["data"]["fashion"], 9)
        self.assertEqual(replaced[1]["hero"]["data"]["equip_fashion"], 8)
        self.assertEqual(self.fight._active_hero_uuid, 1)
        self.assertTrue(self.fight._appoint_char_done)

    # A companion NPC of the teammate is removed first and the rejoin waits until it is flushed.
    def test_swap_waits_for_companion(self):
        self.fight._friendly_npcs = {55: (200, 1, "pal"), 56: (300, 1, "other")}
        self.roster._push_appoint_char(10)
        self.fight.scene_sync._push_remove_npc.assert_called_once_with(55)
        self.assertEqual(self.fight._friendly_npcs, {56: (300, 1, "other")})
        self.assertEqual(self.fight._appoint_rejoin_wait["uuids"], {55})
        self.assertEqual(self.fight.sent().count("gs2c_replace_battle_team"), 1)
        self.roster._flush_appoint_rejoin("done")
        self.assertEqual(self.fight.sent().count("gs2c_replace_battle_team"), 2)
        self.assertIsNone(self.fight._appoint_rejoin_wait)
        self.roster._flush_appoint_rejoin("again")
        self.assertEqual(self.fight.sent().count("gs2c_replace_battle_team"), 2)

    # The controlled hero is on the main slot when it is the hero or unknown, and on a teammate's slot for a teammate unit.
    def test_controlled_hero(self):
        for active, expected in ((None, (1, 1)), (1, (1, 1)), (2002, (2, 2002)), (7, (1, 7)), ("x", (1, 1))):
            self.fight._active_hero_uuid = active
            self.assertEqual(self.roster._controlled_hero(1), expected)

    # A failing destroy push is logged, leaves the swap undone and sends nothing else.
    def test_destroy_push_fails(self):
        # A push that always fails.
        def failing(name, body):
            raise RuntimeError("boom")
        self.fight.push = failing
        self.roster._push_appoint_char(10)
        self.assertIn("(GOBACK) push failed: boom", self.fight.lines()[-1])
        self.assertFalse(self.fight._appoint_char_done)

    # A slot with no buddy on record is destroyed but not rejoined, and a failure while rejoining is logged.
    def test_rejoin_skipped_and_failing(self):
        self.fight.fight_team = {"main_pos": 1, "buddys": [{"pos": 1, "buddy_id": 10}]}
        self.roster._push_appoint_char(10)
        self.assertIn("GOOUT rejoin skipped -- no buddy_id on record for pos 2", self.fight.lines()[-1])
        self.assertEqual(self.fight.sent().count("gs2c_replace_battle_team"), 1)
        self.fight.fight_team = {"main_pos": 1, "buddys": [{"pos": 1, "buddy_id": 10}, {"pos": 2, "buddy_id": 20}]}
        self.fight._appoint_char_done = False
        self.fight._active_hero_uuid = 2002
        self.fight.combat = types.SimpleNamespace(_run_potentials=lambda: 1 / 0)
        self.roster._push_appoint_char(10)
        self.assertIn("GOOUT rejoin failed (destroy from the GOBACK above stands)", self.fight.lines()[-1])


if __name__ == "__main__":
    unittest.main()
