# Tests of the material stages (features/material_stages), with made-up tables.

import contextlib
import io
import random
import unittest
from unittest import mock

import support
from core.router import Request, Router

# The made-up tables: stage 20 drops group 1 and has stars; stage 30 has none and its fight has another number.
TABLES = {
    "material_award_groups": {1: [{"id": 500, "num": 2, "limit": 4}, {"id": 501, "num": 0, "limit": 0},
                                  {"id": 502, "num": 3, "limit": 1}], 2: [{"id": 600, "num": 1}]},
    "material_perrun_group": {20: 1},
    "material_star_conditions": [{"goal": "pass"}, {"goal": "deaths"}, {"goal": "time"}],
    "material_single_room_stages": [(20, 2001), (30, 3001), (5, 50)],
    "material_stage_fight_override": {30: 123456},
}
CATALOG = {"episodes": [{"id": 1, "episode_id": 20, "material_type": 3}, {"id": 2, "episode_id": 30}]}    # list
FIGHT_COSTS = {20: {"cost": [10, 6]}, 5: {}}    # stage 5 is listed without a cost


# Stands in for state_store: stars, teams and characters.
class Store(support.ProfileStore):
    # A new account.
    def reset(self):
        self.profiles, self.stars, self.owned = {}, {}, [7, 8, 9, 10]

    # Stars on a list entry.
    def get_material_point_stars(self, account, entry):
        return self.stars.get(entry, [])

    # Saves stars.
    def mark_material_point_progress(self, account, entry, stars):
        self.stars[entry] = sorted(set(self.stars.get(entry, [])) | set(stars))

    # Owned characters.
    def list_owned_buddy_ids(self, account):
        return list(self.owned)


STORE = Store()    # the saved account
STORE.reset()
# The made-up unlock table: stage 30 opens once stage 20 has a star and may be swept with two stars; stage 20 is open and needs three.
UNLOCK = {"stages": {"1": {"open_episode": 0, "open_star": 0, "sweep_stars": 3},
                     "2": {"open_episode": 20, "open_star": 1, "sweep_stars": 2}}}


# The made-up data files: the unlock table, or else the stage list.
def read(path):
    return UNLOCK if "unlock" in path else CATALOG


# Stands in for the game data reader, with the made-up tables.
def stand_in_gamedata(reader=read):
    module = support.stub_gamedata(reader, "gate/data")
    module.table = TABLES.__getitem__
    return module


STUBS = {    # what the real modules are replaced with
    "gamedata": stand_in_gamedata(),
    "state_store": STORE, "features.seer_level.seer": support.stub("seer", EXP_ITEM=1)}
MODULES = ["features.material_stages." + name for name in ("data", "rules", "gate")]    # rebuilt around the stand-ins
support.forget(*MODULES)
material_gate = support.import_with("features.material_stages.gate", STUBS)    # imports the rules and tables
rules, data = material_gate.rules, material_gate.data    # the ones the gate uses
support.forget(*MODULES)


# The tables and rules.
class RulesTest(unittest.TestCase):
    # A new account.
    def setUp(self):
        STORE.reset()

    # Each stage gets a one-room fight; stages with a drop group also get stars and a first-clear reward.
    def test_stages(self):
        self.assertEqual((data.STAGES[20]["tower_id"], data.STAGES[20]["room_id"]), (20, 2001))
        self.assertEqual((data.STAGES[30]["tower_id"], data.STAGES[30]["room_id"]), (123456, 1230456))
        self.assertIn("star_conditions", data.STAGES[20])
        self.assertNotIn("star_conditions", data.STAGES[30])
        self.assertEqual(data.ID_BY_STAGE, {20: 1, 30: 2})
        self.assertEqual(material_gate.data._room_of_fight(12), 12)

    # Drops come from the named group, or the stage's own, each item drawing once per run.
    def test_drops(self):
        self.assertEqual(rules.drop_table(20), TABLES["material_award_groups"][1])
        self.assertEqual(rules.drop_table(20, 2), TABLES["material_award_groups"][2])
        self.assertEqual((rules.drop_table(20, 9), rules.drop_table(99)), (TABLES["material_award_groups"][1], []))
        random.seed(4)
        awards = rules.roll_drops(rules.drop_table(20), 5)
        self.assertEqual([award["id"] for award in awards], [500, 502])
        self.assertTrue(10 <= awards[0]["count"] <= 20 and 5 <= awards[1]["count"] <= 15)
        self.assertEqual(rules.roll_drops(rules.drop_table(20, 2), None), [{"id": 600, "count": 1}])

    # First-clear rewards are due until stars are earned; sweeps name a stage or its list number.
    def test_stars_and_sweep_stage(self):
        self.assertTrue(rules.first_clear_due("a", 20))
        STORE.stars = {1: [1]}
        self.assertFalse(rules.first_clear_due("a", 20))
        self.assertTrue(rules.first_clear_due("", 20))
        self.assertTrue(rules.first_clear_due("a", 5))
        self.assertEqual([star["is_finish"] for star in rules.star_list("a", 1, 20)], [True, False, False])
        self.assertEqual(rules.star_list("", 2, 30), [])
        self.assertEqual([rules.sweep_stage(n, FIGHT_COSTS) for n in (20, 5, 2, 99, None)], [20, 5, 30, 0, 0])

    # A stage opens when the one before it has its first star, and may be swept only with all the stars its condition asks for.
    # Before, every stage was open and sweepable, and every stage said its first-clear reward had been taken.
    def test_locks_and_sweeps(self):
        self.assertEqual([rules.is_locked("a", entry) for entry in (1, 2)], [False, True])
        self.assertEqual([rules.can_sweep("a", entry) for entry in (1, 2)], [False, False])
        STORE.stars = {1: [1]}
        self.assertEqual([rules.is_locked("a", entry) for entry in (1, 2)], [False, False])
        STORE.stars = {1: [1, 2, 3], 2: [1, 2]}
        self.assertEqual([rules.can_sweep("a", entry) for entry in (1, 2)], [True, True])
        self.assertEqual(rules.stages_opened_by(20), [(2, 30)])
        fresh = rules.stage_entry("a", 2, 30)
        STORE.reset()
        self.assertEqual((fresh["is_lock"], fresh["can_sweep"], fresh["first_reward"]), (False, True, False))
        fresh = rules.stage_entry("a", 2, 30)
        self.assertEqual((fresh["is_lock"], fresh["can_sweep"], fresh["first_reward"]), (True, False, True))
        self.assertEqual(rules.stars_earned("", 1), 0)

    # An unreadable stage list leaves it empty with a warning.
    def test_unreadable(self):
        broken = stand_in_gamedata(mock.Mock(side_effect=OSError("missing")))
        name = "features.material_stages.data"
        support.forget(name)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            empty = support.import_with(name, {"gamedata": broken})
        support.forget(name)
        self.assertEqual((empty.CATALOG, empty.ID_BY_STAGE), ([], {}))
        self.assertIn("WARNING", output.getvalue())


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

    # Records an answer.
    def reply(self, request, body):
        self.events.append(("reply", body))

    # The recorded kinds, without log lines.
    def sent(self):
        return [kind for kind, _detail in self.events if kind != "log"]

    # The first recorded detail of one kind.
    def first(self, kind):
        return next(detail for found, detail in self.events if found == kind)


# The connection side.
class GateTest(unittest.TestCase):
    # A new account and a connection with the feature, playing stage 20.
    def setUp(self):
        STORE.reset()
        self.player, self.router, self.stage, self.team = Player(), Router(), [20], [{"buddys": [1]}]
        record = lambda what: lambda *args, **kwargs: self.player.push(what, (args, kwargs))
        self.materials = material_gate.MaterialStages(self.player, material_gate.MaterialServices(
            current_stage=lambda: self.stage[0], fight_costs=FIGHT_COSTS, exp_per_stamina=10, grant_exp=record("exp"),
            grant_items=record("items"), push_progress=record("progress"),
            meets_star=lambda goal, elapsed, died: goal["goal"] != "deaths" or not died,
            count_stamina=record("stamina"), count_clears=record("clears"), current_team=lambda: self.team[0],
            team_view=lambda team: [team]))
        self.materials.register(self.router)

    # A won fight pays experience and drops, sends the result, then records and sends the stars.
    def test_win(self):
        self.materials.drop_id = 2
        self.materials.finish(20, 33.0, None, died_hero_count=1)
        self.assertEqual(self.player.sent(), ["exp", "progress", "items", "clears", "gs2c_new_material_epi_data",
                                              "gs2c_new_material_epi_data"])    # the stage, then stage 30, which it opens
        self.assertEqual(self.materials.result_awards,
                         [{"id": 600, "count": 1}, {"id": 3, "count": 10}, {"id": 1, "count": 60}])
        self.assertEqual(self.player.first("items"), (([(600, 1), (3, 10)],), {"popup": False}))
        self.assertEqual(STORE.stars, {1: [1, 3]})
        self.materials.finish(20, 33.0)
        self.assertNotIn({"id": 3, "count": 10}, self.materials.result_awards)

    # A lost fight pays no rewards or stars; results for another stage are ignored.
    def test_loss(self):
        self.materials.finish(20, 5.0, won=False)
        self.assertEqual((self.player.sent(), self.materials.result_awards), (["exp", "progress"], []))
        self.player.events.clear()
        self.materials.finish(30, 5.0)
        self.materials.hero_died(30)
        self.assertEqual(self.player.sent(), [])
        self.materials.hero_died(20)
        self.assertEqual(self.player.first("progress")[1], {"override_died_arg": [-1, 0]})

    # Stages without a stage list number or goals record nothing; a failed stage update is only logged.
    def test_star_edges(self):
        self.stage[0] = 30
        self.materials.finish(30, 5.0)
        self.assertEqual(STORE.stars, {})
        self.stage[0] = 20
        self.player.account_id = ""
        self.materials.finish(20, 5.0)
        self.assertEqual(STORE.stars, {})
        self.player.account_id = "a"
        push = self.player.push
        self.player.push = lambda name, body: (_ for _ in ()).throw(RuntimeError("gone")) if "epi" in name else push(name, body)
        self.materials.finish(20, 5.0)
        self.assertIn("failed", self.player.events[-1][1])

    # Sweeping pays every run's drops and experience, counts it and shows the squad; a stage without all its stars is refused.
    def test_sweep(self):
        self.router.dispatch(Request("c2gs_material_episode_sweep", 1, 1, {"episode_id": 20, "multi": 3, "drop_id": 2}))
        self.assertEqual((self.player.sent(), self.player.first("reply")["errcode"]), (["reply"], material_gate.REFUSED))
        STORE.stars = {1: [1, 2, 3]}
        self.player.events.clear()
        self.router.dispatch(Request("c2gs_material_episode_sweep", 1, 1, {"episode_id": 20, "multi": 3, "drop_id": 2}))
        self.assertEqual(self.player.sent(), ["items", "stamina", "clears", "exp", "reply"])
        reply = self.player.first("reply")
        self.assertEqual((reply["award_list"], reply["battle_buddy_data"]),
                         ([{"id": 600, "count": 3}, {"id": 1, "count": 180}], [{"buddys": [1]}]))
        self.player.events.clear()
        self.router.dispatch(Request("c2gs_material_episode_sweep", 1, 1, {"episode_id": 99, "multi": "x"}))
        self.assertEqual(self.player.sent(), ["reply"])    # a stage that is not in the list cannot be swept

    # Without a current squad, a saved team is shown, else the first characters owned, else nothing.
    def test_sweep_squad(self):
        self.team[0] = None
        STORE.profiles = {"a": {"fight_teams": {"1": {"buddys": []}, "2": {"buddys": [2]}}}}
        self.assertEqual(self.materials._sweep_team(), {"buddys": [2]})
        STORE.profiles = {}
        self.assertEqual([spot["buddy_id"] for spot in self.materials._sweep_team()["buddys"]], [7, 8, 9])
        STORE.owned = []
        self.assertIsNone(self.materials._sweep_team())
        with mock.patch.object(STORE, "load_profile", side_effect=RuntimeError("gone")):
            with mock.patch.object(STORE, "list_owned_buddy_ids", side_effect=RuntimeError("gone")):
                self.assertIsNone(self.materials._sweep_team())

    # The stage list and the "new" mark.
    def test_list(self):
        STORE.stars = {1: [1]}
        self.materials.push_list()
        listed = self.player.first("gs2c_new_material_epi_list")["new_material_epi_list"]
        self.assertEqual([entry["index"] for entry in listed[:2]], [1, 2])
        self.player.events.clear()
        self.router.dispatch(Request("c2gs_click_new_material_epi", 1, 1, {"epi_index": 1}))
        self.assertEqual(self.player.sent(), ["reply"])
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.materials.push_list()
        self.assertIn("failed", self.player.events[-1][1])


if __name__ == "__main__":
    unittest.main()
