# Tests of the Tome of Fate run (features/tome_of_fate run, tower and cards), with made-up tables.

import contextlib
import io
import os
import unittest
from unittest import mock

import support

# The made-up data files, by name. Segments 1 and 2 belong to sect 7; segment 1's branch 11 has two levels.
TABLES = {
    "curse_equation.json": {
        "equation": {"1": {"BranchList": [11, 12], "Sect": [{"Sect": 7}]}, "2": {"BranchList": [], "Sect": [{"Sect": 7}]},
                     "3": {"BranchList": [12], "Sect": [{"Sect": 8}]}},
        "equation_group": {"100": {"DropType": 2, "FixedDrop": [1, 3]}, "101": {"DropType": 2, "FixedDrop": [1, 2]},
                           "200": {"DropType": 1, "RandomDrop": [1, 2, 3], "DropCount": 2, "RefreshCount": 1}},
        "equation_branch": {"11": [{"Lv": 2, "Sect": [{"Sect": 7, "Count": 4}]},
                                   {"Lv": 1, "Sect": [{"Sect": 7, "Count": 2}]}],
                            "12": [{"Lv": 1, "Sect": [{"Sect": 8, "Count": 1}]}]}},
    "curse_sect_skill.json": {"sects": {"7": 700}},
    "curse_fight_room.json": {"groups": {"5": [[501, 1], [502, 3], [503, 0]], "6": []}},
    "curse_ring_points.json": {"episodes": {"500": {
        "tower_id": 50, "config_id": 1, "difficulty": "Hard", "curse_group": 5, "consume_item_id": None,
        "consume_count": 0, "unlock_after_episode_id": None, "reward_count": 100,
        "floors": [{"room_id": 90, "cards": [{"id": 1, "arg": [5]}, {"id": 2, "arg": [9]}, {"id": 3}]},
                   {"room_id": 91, "cards": []}]}}},
    "curse_ring_meta.json": {"bless": {}, "good_group": {}, "destiny_level": []},
    "curse_destiny_drops.json": {"rings": {}},
    "curse_save_cfg.json": {"save_cfg": {}, "episode_save_id": {}, "quick_fight_config_ids": [1]},
}


# One made-up data file.
def read(path):
    return TABLES[os.path.basename(path)]


# Stands in for state_store: the unfinished run, run results and keys.
class Store(support.ProfileStore):
    # A new account.
    def reset(self):
        self.active, self.cleared, self.results, self.res = None, 0, {}, {11: 3}

    # The unfinished run.
    def get_curse_ring_active_run(self, account):
        return self.active

    # Forgets it.
    def clear_curse_ring_active_run(self, account):
        self.cleared += 1

    # A ring's last result.
    def get_curse_run_result(self, account, stage):
        return self.results.get(stage)

    # Saves a result.
    def set_curse_run_result(self, account, stage, result):
        self.results[stage] = result

    # Currency amounts.
    def get_res_amounts(self, account):
        return dict(self.res)

    # Changes a currency.
    def add_res_amount(self, account, item, count):
        self.res[item] = self.res.get(item, 0) + count


STORE = Store()    # the saved account
STORE.reset()
ACHIEVEMENTS = support.stub("features.achievements.rules", bump=mock.Mock())    # counts segment achievements
RIG = support.stub("test_rig", forced_segment_group=mock.Mock(return_value=None))    # the developer's segment order
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub_gamedata(read), "state_store": STORE, "test_rig": RIG,
    "features.achievements.rules": ACHIEVEMENTS}
# Modules rebuilt around the stand-ins, and forgotten again so other tests do not find them.
MODULES = ["features.achievements.rules"] + ["features.tome_of_fate." + name for name in (
    "data", "course_data", "run_data", "cards", "tower", "run", "run_gate")]
support.forget(*MODULES)
run_gate = support.import_with("features.tome_of_fate.run_gate", STUBS)    # imports the run rules and tables
run, tower = run_gate.run, run_gate.tower    # the run's state and tower the gate uses
cards = tower.cards    # card rooms
data, rings_data = run_gate.run_data, run_gate.data    # the run tables and the ring tables
support.forget(*MODULES)


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "a"    # any logged-in account

    # Starts with nothing recorded.
    def __init__(self):
        self.events = []    # what happened, as (kind, detail), kept in order because order matters

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a message sent to the game.
    def push(self, name, body):
        self.events.append((name, body))

    # The recorded kinds, without log lines.
    def sent(self):
        return [kind for kind, _detail in self.events if kind != "log"]

    # The first recorded detail of one kind.
    def first(self, kind):
        return next(detail for found, detail in self.events if found == kind)


# Card rooms and the tower.
class TowerTest(unittest.TestCase):
    # A card's room is drawn by weight from its group; a card without one uses the floor's room.
    def test_card_rooms(self):
        card = {"id": 1, "arg": [5]}
        self.assertTrue(cards.has_fight_room(card))
        self.assertFalse(cards.has_fight_room({"id": 2, "arg": [6]}))
        self.assertFalse(cards.has_fight_room({"id": 3}))
        rooms = {cards.room_id(500, floor, card, 90) for floor in range(200)}
        self.assertEqual(rooms, {501, 502})
        self.assertEqual(cards.room_id(500, 1, card, 90), cards.room_id(500, 1, card, 90))
        self.assertEqual(cards.room_id(500, 1, {"id": 3}, 90), 90)

    # The tower lists each floor's own room and the fight cards' rooms, with the last result's summary.
    def test_tower(self):
        info = rings_data.STAGES[500]
        body = tower.tower(500, info, 50, 9, 7, {}, ["team"], 2)
        self.assertEqual((body["cur_floor_idx"], body["tower_uuid"], body["battle_exchange_item"]), (2, 7, []))
        self.assertEqual([room["room_num"] for room in body["floor_list"][0]["room_tbl"]], [0, 1])
        self.assertEqual((body["curse_tower_data"]["main_pos"], body["curse_tower_data"]["buddy_list"]), (2, ["team"]))
        result = {"main_pos": 3, "reward_item": 29, "reward_count": 5, "fight_round": 4, "ability_count": 2}
        body = tower.tower(500, info, 50, 0, 7, result, [], 2)
        self.assertEqual((body["start_floor_idx"], body["curse_tower_data"]["main_pos"]), (1, 3))
        self.assertEqual(body["battle_exchange_item"], [{"id": 29, "count": 5}])
        first, second = body["floor_list"][0]["room_tbl"]
        self.assertIsNot(first["lock_list"], second["lock_list"])


# The run's state and segments.
class RunRulesTest(unittest.TestCase):
    # A new run state.
    def setUp(self):
        self.state = run.RunState()

    # Snapshots keep their saved names and come back as they were.
    def test_snapshot(self):
        self.state.start(7)
        self.state.floor, self.state.segments = 3, {1: {"branch_id": 0, "level": 0}}
        saved = self.state.snapshot()
        other = run.RunState()
        other.restore(saved)
        self.assertEqual(other.snapshot(), saved)
        other.restore({})
        self.assertEqual((other.floor, other.next_offer_uuid, other.segments), (3, 1, {}))

    # The opening offer is the fixed group whose segments all belong to the sect.
    def test_offers(self):
        self.assertEqual((run.opening_group(7), run.opening_group(8)), (101, None))
        fixed = run.make_offer(self.state, 500, 101)
        self.assertEqual((fixed["uuid"], fixed["drop_equations"]), (1, [1, 2]))
        drawn = run.make_offer(self.state, 500, 200)
        self.assertEqual((drawn["uuid"], len(set(drawn["drop_equations"])), drawn["refresh_count"]), (2, 2, 1))

    # Only random offers with redraws left can be redrawn.
    def test_refresh_and_select(self):
        self.state.offer = run.make_offer(self.state, 500, 101)
        self.assertEqual(run.refresh(self.state, 500, 1), (data.REFRESH_REFUSED, None))
        self.assertIsNone(run.select(self.state, 9, 1))
        self.assertIsNone(run.select(self.state, 1, 3))
        self.assertIsNone(run.select(self.state, 1, None))
        self.assertEqual(run.select(self.state, 1, 2), 2)
        self.assertIsNone(run.select(self.state, 1, 1))
        self.state.offer = run.make_offer(self.state, 500, 200)
        self.state.offer["refresh_count"] = 1
        self.assertEqual(run.refresh(self.state, 500, 2)[0], 0)
        self.assertEqual(run.refresh(self.state, 500, 2), (data.REFRESH_REFUSED, None))
        fixed = run.make_offer(self.state, 500, 101)
        fixed["refresh_count"], self.state.offer = 1, fixed
        self.assertEqual(run.refresh(self.state, 500, 3), (data.REFRESH_REFUSED, None))

    # Levels rise with fragments, in order, and never fall.
    def test_levels(self):
        self.state.segments = {1: {"branch_id": 0, "level": 0}, 2: {"branch_id": 0, "level": 0}}
        self.assertEqual([segment for segment, _row in run.raise_levels(self.state, {7: 1})], [])
        self.assertEqual([segment for segment, _row in run.raise_levels(self.state, {8: 1})], [1])
        self.assertIsNone(run.choose_branch(self.state, 1, 99))
        self.assertIsNone(run.choose_branch(self.state, 5, 11))
        run.choose_branch(self.state, 1, 11)
        self.assertEqual(list(run.raise_levels(self.state, {7: 3})), [])
        self.assertEqual(len(list(run.raise_levels(self.state, {7: 4}))), 1)
        self.assertEqual((self.state.segments[1]["level"], list(run.raise_levels(self.state, {}))), (2, []))

    # A developer can set a level on a branch, or let the player pick one first.
    def test_forced_levels(self):
        self.state.segments = {1: {"branch_id": 0, "level": 0}, 2: {"branch_id": 0, "level": 0}}
        self.assertFalse(run.force_level(self.state, 2, 3, 1))
        self.assertFalse(run.force_level(self.state, 9, 3, 1))
        self.assertFalse(run.force_level(self.state, 1, 3, 5))
        self.assertTrue(run.force_level(self.state, 1, 3, 2))
        self.assertEqual(self.state.segments[1], {"branch_id": 12, "level": 3})
        self.assertTrue(run.force_level(self.state, 1, 2, 0))
        self.assertEqual(self.state.segments[1], {"branch_id": 0, "level": 1, "rig_target_level": 2})


# The connection side.
class RunGateTest(unittest.TestCase):
    # A new account and a run whose services are recorded.
    def setUp(self):
        STORE.reset()
        RIG.forced_segment_group.return_value = None
        self.player, self.stage = Player(), [500]
        record = lambda what: lambda *args, **kwargs: self.player.push(what, args)
        self.rings, self.saves = mock.Mock(), mock.Mock()
        self.rings.open_quick_chests.return_value = {28: 5, 29: 0}
        self.tome = run_gate.TomeRun(self.player, run_gate.RunServices(
            current_stage=lambda: self.stage[0], team=lambda: [], team_leader=lambda: 1, tower_uuid=lambda: 0,
            push_progress=record("progress"), push_resources=record("resources"), push_resource=record("resource"),
            grant_items=record("items"), push_achievements=record("achievements"), unlock_album=record("album"),
            rings=self.rings, saves=self.saves))

    # Starting forgets the old run; a quick clear takes its sect and build.
    def test_start(self):
        self.tome.start(7)
        self.assertEqual((STORE.cleared, self.tome.state.school), (1, 7))
        self.saves.start_quick.return_value = (2, None)
        self.assertEqual(self.tome.start_quick(500, {}, {}), 2)
        self.saves.start_quick.return_value = (0, {"file": {"sect": 8}})
        self.assertEqual((self.tome.start_quick(500, {}, {}), self.tome.state.school), (0, 8))
        self.player.account_id = ""
        self.tome.start(7)
        self.assertEqual(STORE.cleared, 1)

    # Login goes back to the unfinished run's floor, dropping runs of missing stages.
    def test_restore_floor(self):
        self.tome.restore_floor()
        STORE.active = {"episode_id": 500, "floor_idx": 9}
        self.tome.restore_floor()
        self.assertEqual(self.tome.state.floor, 2)
        STORE.active = {"episode_id": 1}
        self.tome.restore_floor()
        self.assertEqual(STORE.cleared, 1)
        self.player.account_id = ""
        self.tome.restore_floor()
        self.assertEqual(STORE.cleared, 1)

    # A restored state resends its segments and waiting offer.
    def test_restore(self):
        self.tome.restore({"equations": {1: {"branch_id": 2, "level": 1, "other": 5}}, "equation_drop": {"uuid": 3}})
        body = self.player.first("gs2c_curse_equation_list")
        self.assertEqual(body, {"equations": [{"id": 1, "branch_id": 2, "level": 1}], "equation_drops": [{"uuid": 3}]})
        self.assertEqual(self.tome.snapshot()["equation_drop"], {"uuid": 3})
        self.player.events.clear()
        self.tome.restore({})
        self.assertEqual(self.player.first("gs2c_curse_equation_list")["equation_drops"], [])
        self.assertEqual(self.tome.tower_info(50)["tower_uuid"], 1)

    # Leaving mid-run resends the tower; floor moves apply only to the stage being played.
    def test_floors(self):
        self.tome.keep_on_quit()
        self.tome.advance_floor(500, 2)
        self.assertEqual((self.player.sent(), self.tome.state.floor), (["progress", "progress"], 2))
        self.player.events.clear()
        self.tome.advance_floor(7, 1)
        self.stage[0] = 7
        self.tome.keep_on_quit()
        self.assertEqual(self.player.sent(), [])
        self.stage[0] = 500
        self.tome._services = self.tome._services._replace(push_progress=mock.Mock(side_effect=RuntimeError("gone")))
        self.tome.keep_on_quit()
        self.assertIn("failed", self.player.events[-2][1])

    # A completed ring pays, records the result and keeps the build.
    def test_finish(self):
        self.tome.state.school = 7
        self.tome.finish(500, 3, 2, 4, 1, build={"ornaments": []})
        self.assertEqual(self.player.sent(), ["items", "achievements"])
        self.rings.record_floors_passed.assert_called_once_with(500, 2)
        self.assertEqual(STORE.results[500]["reward_count"], 100)
        self.saves.keep_run_build.assert_called_once_with(500, {"ornaments": []}, {}, 7)
        self.player.events.clear()
        self.tome.finish(500, 1, 1)
        self.tome.finish(9, 1, 1)
        self.assertEqual(self.player.sent(), ["items", "achievements"])
        self.assertEqual(self.saves.keep_run_build.call_count, 1)

    # A quick clear is paid times its multiple, takes the keys held and shows what was received.
    def test_quick_finish(self):
        quick = {"mult": 3, "keys": 5, "key_item": 11}
        self.tome.state.quick = quick
        self.tome.finish(500, 1, 1, elapsed_seconds=12.0)
        self.assertEqual(self.player.sent(), ["items", "resources", "resource", "progress"])
        self.assertEqual(STORE.res[11], 0)
        self.rings.open_quick_chests.assert_called_once_with(rings_data.STAGES[500], 3)
        self.assertEqual((self.tome.state.quick_awards, self.tome.state.quick),
                         ([{"id": 29, "count": 300}, {"id": 28, "count": 5}], None))
        self.tome.state.quick = {"mult": 1, "keys": 1, "key_item": 11}
        self.player.events.clear()
        self.tome.finish(500, 1, 1)    # no keys left
        self.assertEqual(self.player.sent(), ["items"])
        self.tome._services = self.tome._services._replace(push_progress=mock.Mock(side_effect=RuntimeError("gone")))
        self.tome.state.quick = {"mult": 1}
        self.tome.finish(500, 1, 1, elapsed_seconds=1.0)
        self.assertIsNone(self.tome.state.quick)

    # Task card rewards are given when logged in.
    def test_task_reward(self):
        self.tome.grant_task_reward(5, 2)
        self.player.account_id = ""
        self.tome.grant_task_reward(5, 2)
        self.tome.finish(500, 1, 1)
        self.assertEqual(self.player.sent(), ["items"])

    # The opening segments are offered once, for the sect or a developer's group.
    def test_offering_segments(self):
        self.tome.maybe_offer_segments()
        self.tome.state.school = 8
        self.tome.maybe_offer_segments()
        self.assertEqual(self.player.sent(), [])
        self.tome.state.school = 7
        self.tome.maybe_offer_segments()
        self.tome.maybe_offer_segments()
        self.assertEqual(self.player.sent(), ["gs2c_curse_equation_list"])
        RIG.forced_segment_group.return_value = 200
        self.tome.state.offered = False
        self.tome.maybe_offer_segments()
        self.assertEqual(self.tome.state.offer["group_id"], 200)
        self.tome.state.offered = False
        with mock.patch.object(data, "OFFER_SEGMENTS", False):
            self.tome.maybe_offer_segments()
        self.assertFalse(self.tome.state.offered)

    # Choosing a segment and its branch announces each level and counts the achievements.
    def test_choosing_segments(self):
        self.tome.state.school = 7
        self.tome.maybe_offer_segments()
        offer = self.tome.state.offer
        self.player.events.clear()
        self.assertEqual(self.tome.select_segment(offer["uuid"], 9), rings_data.BAD_REQUEST)
        self.assertEqual(self.tome.select_segment(offer["uuid"], 1), 0)
        self.assertEqual(self.player.sent(), ["album", "gs2c_curse_equation_update"])
        self.assertEqual(self.tome.refresh_segments(offer["uuid"]), (data.REFRESH_REFUSED, None))
        self.player.events.clear()
        self.tome.sync_segment_levels({8: 1})
        self.assertEqual(self.player.sent(), ["achievements", "gs2c_curse_equation_update"])
        ACHIEVEMENTS.bump.assert_any_call("a", "tome_seg_upgrade")
        self.assertEqual(self.tome.select_branch(1, 99), rings_data.BAD_REQUEST)
        self.tome.state.phrase_counts = {7: 4}
        self.player.events.clear()
        self.assertEqual(self.tome.select_branch(1, 11), 0)
        self.assertEqual(self.tome.state.segments[1]["level"], 2)

    # A developer's level order waits for the branch pick, then applies.
    def test_forced_segments(self):
        self.tome.state.segments = {1: {"branch_id": 0, "level": 0}}
        self.tome.force_segment_level(9, 2, 1)
        self.tome.force_segment_level(1, 5, 1)
        self.tome.state.segments = {1: {"branch_id": 0, "level": 0}}
        self.tome.force_segment_level(1, 5, 0)
        self.tome.state.phrase_counts = {}
        self.tome.select_branch(1, 11)
        self.assertEqual(self.tome.state.segments[1]["level"], 5)

    # A failed achievement count is only logged.
    def test_achievement_failure(self):
        with mock.patch.object(ACHIEVEMENTS, "bump", side_effect=RuntimeError("gone")):
            self.tome._segment_achievements(upgraded=True)
        self.assertIn("failed", self.player.events[-1][1])

    # Missing tables leave segments, skills and card rooms empty with warnings.
    def test_unreadable(self):
        broken = support.stub_gamedata(mock.Mock(side_effect=OSError("missing")))
        name = "features.tome_of_fate.run_data"
        support.forget(name)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            empty = support.import_with(name, {"gamedata": broken})
        support.forget(name)
        self.assertEqual((empty.SEGMENTS, empty.SEGMENT_GROUPS, empty.SEGMENT_BRANCHES, empty.SECT_SKILLS,
                          empty.CARD_ROOM_GROUPS), ({}, {}, {}, {}, {}))
        self.assertEqual(output.getvalue().count("WARNING"), 3)


if __name__ == "__main__":
    unittest.main()
