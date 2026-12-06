# Tests of Minesweeper (features/minesweeper), with a made-up event table.

import random
import unittest
from unittest import mock

import support
from core.router import Request, Router

NOW = [500]    # the stand-in clock
# A made-up event: tile 2 exit, 3 gold item, 5 blessing, 4 shop, 6 monster, 7 boss, 8 health item, 9 score item.
TABLE = {
    "activity_id": 39,
    "misc": {"row": 5, "col": 7, "stamina_limit": 100, "repeat_buddy_stamina": 10, "stamina_sub": [[60, 5], [90, 10]]},
    "activity": {"base_floor": 10, "open_time": 100, "stop_time": 900,
                 "groups": [{"begin": 100, "end": 900, "group_id": 1}, {"begin": 400, "end": 600, "group_id": 2},
                            {"begin": 700, "end": 800, "group_id": 3}]},
    "chapters": [{"id": 1, "group_id": 1, "level": 1, "bless_pool": 1, "buff_id": 70, "knowledge_level_id": 1,
                  "score_award_id": 1},
                 {"id": 2, "group_id": 2, "level": 20, "bless_pool": 1, "buff_id": 0, "knowledge_level_id": 1,
                  "score_award_id": 1},
                 {"id": 3, "group_id": 2, "level": 1, "bless_pool": 1, "buff_id": 71, "knowledge_level_id": 1,
                  "score_award_id": 1}],
    "grids": {"1": {"type": 1, "args": [], "drop": []}, "2": {"type": 2, "args": [], "drop": [], "score": 5},
              "3": {"type": 3, "args": [1, 100], "drop": []}, "8": {"type": 3, "args": [2, 30], "drop": []},
              "9": {"type": 3, "args": [3, 7], "drop": []}, "4": {"type": 7, "args": [1], "drop": []},
              "5": {"type": 6, "args": [0, 100], "drop": []},
              "6": {"type": 4, "args": [1], "drop": [[3, 1]], "score": 250, "award_time": 100, "award_score": 100},
              "7": {"type": 5, "args": [1], "drop": [], "score": 1000}, "10": {"type": 6, "args": [100], "drop": []}},
    "episode_groups": {"1": [900]},
    "shop": {"1": [{"id": 1, "award_type": 1, "award_param": 40, "cost": 10},
                   {"id": 2, "award_type": 2, "award_param": 40, "cost": 10},
                   {"id": 3, "award_type": 3, "award_param": 40, "cost": 10},
                   {"id": 4, "award_type": 4, "award_param": 5, "cost": 10}]},
    "bless_pools": {"1": [[11, 100], [12, 100], [13, 100]]},
    "blesses": {"11": {"quality": 1, "can_repeat": False, "magic": [800]},
                "12": {"quality": 2, "can_repeat": False, "magic": [801, 0]},
                "13": {"quality": 2, "can_repeat": True, "magic": [802]}},
    "bless_qualities": {"1": 1, "2": 8},
    "floors": {"1": {"1": {"monster_limit": 2, "fixed": [[1, 7, 6]], "random": [[2, 1], [1, 1], [6, 2], [3, 2]]}},
               "2": {"1": {"monster_limit": 1, "fixed": [], "random": []}}},
    "levels": {"1": [{"need_score": 0, "buffs": [60]}, {"need_score": 100, "buffs": [61]},
                     {"need_score": 200, "buffs": [62], "start": 10_000}]},
    "score_awards": {"1": [{"key_id": 1, "need_score": 100, "items": [[3, 40]]},
                           {"key_id": 2, "need_score": 900, "items": [[4, 1]]}]},
    "battles": [{"epi_id": 900, "tower_id": 9, "floor_id": 90, "room_num": 1, "room_id": 91, "scene_logic": "x"}],
}


# Stands in for state_store: the saved event progress.
class Store(support.ProfileStore):
    pass


STORE = Store()    # the saved account
RIG = support.stub("test_rig", minesweeper_only_magics=mock.Mock(return_value={}),    # developer switches
                   minesweeper_all_strategies=mock.Mock(return_value=False),
                   minesweeper_all_strategies_level=lambda: 2, minesweeper_skip_magics=mock.Mock(return_value=[]))
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub("gamedata", DATA_DIR="data", read_json=lambda path: TABLE), "state_store": STORE,
    "clock": support.stub("clock", time=lambda: NOW[0]), "test_rig": RIG}
MODULES = ["features.minesweeper." + name for name in ("data", "floors", "rules", "gate")]    # rebuilt
support.forget(*MODULES)
mine_gate = support.import_with("features.minesweeper.gate", STUBS)    # imports the rules, floors and table
rules, data = mine_gate.rules, mine_gate.data    # the ones the gate uses
floors = rules.floors    # floor building
support.forget(*MODULES)


# A tile at `index` with a tile id, shown unless said otherwise.
def tile(index, tile_id, state=1, args=()):
    return {"index": index, "row": 1, "col": index, "state": state, "grid_id": tile_id, "args": list(args),
            "buy_shop_id": []}


# A run whose floor is the given tiles.
def run_of(*tiles, **values):
    run = {"floor": 1, "hp": 50, "gold": 100, "score": 0, "bless": [], "record_buddy": [], "open_all": False,
           "grids": list(tiles)}
    run.update(values)
    return run


# Floor building.
class FloorTest(unittest.TestCase):
    # A floor places fixed tiles, then one entrance on the left, one exit on the right, and battles away from it.
    def test_build(self):
        for seed in range(40):
            tiles = floors.build(1, 5, [], random.Random(seed))
            kinds = [floors.tile_type(t["grid_id"]) for t in tiles]
            self.assertEqual((len(tiles), kinds.count(1), kinds.count(2), kinds.count(4)), (35, 1, 1, 3))
            entrance = next(t for t in tiles if t["grid_id"] == 1)
            self.assertEqual((entrance["state"], entrance["col"] <= 3), (1, True))
            self.assertGreaterEqual(next(t for t in tiles if t["grid_id"] == 2)["col"], 5)
            self.assertEqual(tiles[6]["grid_id"], 6)
        self.assertEqual(floors.build(1, 1, [], random.Random(7)), floors.build(1, 1, [], random.Random(7)))
        empty = floors.build(3, 1, [])    # a layout with no entrance gets one
        self.assertEqual([floors.tile_type(t["grid_id"]) for t in empty].count(1), 1)
        self.assertEqual(floors.monster_total(1, 9), 2)

    # Battles take tiles near the entrance only when nothing else is left.
    def test_crowded_floor(self):
        plan = {"monster_limit": 1, "fixed": [], "random": [[1, 1], [6, 40]]}
        with mock.patch.object(floors, "layout", return_value=plan):
            tiles = floors.build(1, 1, [], random.Random(1))
        self.assertEqual(sum(1 for t in tiles if t["grid_id"] == 6), 34)

    # Tiles get stages, blessings and shop blessings; unknown tiles are empty.
    def test_tiles(self):
        rng = random.Random(2)
        chapter = data.CHAPTERS[1]
        self.assertEqual(floors.new_tile(9, 6, chapter, [], rng)["args"], [900])
        self.assertEqual(floors.new_tile(9, 10, chapter, [], rng)["args"], [11])
        self.assertEqual(floors.new_tile(9, 4, chapter, [], rng)["args"][0], 4)
        self.assertEqual((floors.new_tile(9, 99, chapter, [], rng)["args"], floors.tile_type(99)), ([], 0))
        self.assertIn(floors.roll_blessing([100], 1, [11], rng), (12, 13))    # quality 1 is held
        with mock.patch.dict(data.TABLE["bless_pools"], {"1": [[11, 1]]}):
            self.assertEqual(floors.roll_blessing([0, 0], 1, [11], rng), 0)


# The play rules.
class RulesTest(unittest.TestCase):
    # A new account during group 2, whose tiers are 2 and 3.
    def setUp(self):
        STORE.profiles.clear()
        NOW[0] = 500

    # The latest open group counts; the tier follows the Seer level unless a run is in progress.
    def test_tiers(self):
        self.assertEqual([rules.active_group(now) for now in (50, 200, 500, 750, 950)], [None, 1, 2, 3, None])
        self.assertEqual(rules.active_group(), 2)
        with mock.patch.dict(data.TABLE["activity"], {"groups": []}):
            self.assertIsNone(rules.active_group())
        self.assertEqual((rules.tier_for(2, 5), rules.tier_for(2, 25), rules.tier_for(1, 0)), (3, 2, 1))
        saved = rules.load("a")
        rules.tier_state(saved, 2)["run"] = {"floor": 1}
        rules.save("a", saved)
        self.assertEqual(rules.current_chapter(rules.load("a"), 2, 1), 2)
        self.assertEqual(rules.routes()[900]["tower_id"], 9)

    # The screen shows the run's values, and its tiles when wanted.
    def test_entry(self):
        progress = rules.tier_state(rules.load("a"), 1)
        self.assertEqual((rules.entry(1, progress)["floor_idx"], "grids" in rules.entry(1, progress)), (0, False))
        rules.start_run(progress, 1, random.Random(1))
        self.assertEqual((rules.entry(1, progress)["blood_count"], len(rules.entry(1, progress)["grids"])), (100, 35))
        self.assertNotIn("grids", rules.entry(1, progress, False))

    # Items are taken once; blessings need a free slot.
    def test_items_and_blessings(self):
        run = run_of(tile(1, 3), tile(2, 8), tile(3, 9), tile(4, 5, args=[11]), tile(5, 5, args=[11]), tile(6, 5),
                     tile(7, 3, state=0))
        for index in (1, 2, 3, 4):
            self.assertEqual(rules.use_tile(1, run, index, [])[0], 0, index)
        self.assertEqual((run["gold"], run["hp"], run["score"], run["bless"]), (200, 80, 7, [11]))
        for index, answer in ((1, 1), (5, 2), (6, 2), (7, 1), (0, 1), (99, 1)):
            self.assertEqual(rules.use_tile(1, run, index, [])[0], answer, index)
        self.assertEqual(rules.open_tile(run, 7), (0, []))
        self.assertEqual(rules.open_tile(run, 7)[0], data.REFUSED)

    # Each shop item gives its reward once, if affordable; its blessing needs a slot.
    def test_shop(self):
        run = run_of(tile(1, 4, args=[4, 13]), gold=45)
        for item in (1, 2, 3, 4):
            self.assertEqual(rules.use_tile(1, run, 1, [item])[0], 0, item)
        self.assertEqual((run["gold"], run["hp"], run["score"], run["bless"]), (45 + 40 - 40, 90, 40, [13]))
        for wanted in ([1], [9], []):
            self.assertEqual(rules.use_tile(1, run, 1, wanted)[0], data.CANNOT_TAKE, wanted)
        for held in ([4, 0], []):
            full = run_of(tile(1, 4, args=held))
            self.assertEqual(rules.use_tile(1, full, 1, [4])[0], data.NO_BLESSING_SLOT)
        poor = run_of(tile(1, 4), gold=0)
        self.assertEqual(rules.use_tile(1, poor, 1, [1])[0], data.CANNOT_TAKE)

    # The exit waits for revealed monsters, then builds the next floor; no stamina, no moves.
    def test_exit(self):
        run = run_of(tile(1, 2), tile(2, 6), tile(3, 1))
        self.assertEqual(rules.use_tile(1, run, 1, [])[0], data.MONSTERS_LEFT)
        run["grids"][1]["state"] = 2
        self.assertEqual(rules.use_tile(1, run, 3, []), (data.REFUSED, [], False))
        self.assertEqual(rules.use_tile(1, run, 1, []), (0, [], True))
        self.assertEqual((run["floor"], run["score"], len(run["grids"])), (2, 5, 35))
        self.assertEqual(rules.use_tile(1, run_of(tile(1, 2), hp=0), 1, [])[0], data.REFUSED)

    # Revealing everything takes the items; resetting rebuilds and revives; blessings can be given up.
    def test_whole_floor(self):
        run = run_of(tile(1, 3, state=0), tile(2, 6), tile(3, 8), tile(4, 99, state=2))
        changed = rules.open_all(run)
        self.assertEqual(([t["index"] for t in changed], run["gold"], run["hp"], run["open_all"]), ([1, 3], 200, 80, True))
        run.update(hp=0, record_buddy=[1])
        rules.reset_floor(1, run, random.Random(1))
        self.assertEqual((run["hp"], run["record_buddy"], run["open_all"]), (100, [], False))
        rules.reset_floor(1, run)
        run["bless"] = [11]
        self.assertEqual((rules.remove_blessing(run, 11), rules.remove_blessing(run, 11)), (0, data.REFUSED))

    # Battles cost stamina for time and tired characters, score with a time bonus and drop a tile.
    def test_battles(self):
        self.assertEqual([rules.time_cost(seconds) for seconds in (0, 60, 100)], [0, 5, 10])
        run = run_of(tile(1, 6), tile(2, 7), tile(3, 3))
        changed, cost = rules.battle_won(1, run, 1, 50.0, [5, 6], random.Random(1))
        self.assertEqual((changed[0]["grid_id"], cost, run["score"], run["record_buddy"]), (3, 0, 300, [5, 6]))
        changed, cost = rules.battle_won(1, run, 2, 95, [5, 7])
        self.assertEqual((changed[0]["state"], cost, run["hp"], run["score"]), (2, 20, 30, 1300))
        for index in (2, 3, 99):
            self.assertEqual(rules.battle_won(1, run, index, None, []), ([], 0), index)

    # Knowledge levels add skills once started; each held blessing raises its skill, to the top level.
    def test_skills(self):
        self.assertEqual(rules.knowledge_level(1, 250)["buffs"], [61])
        self.assertEqual(rules.knowledge_level(1, 250, now=20_000)["buffs"], [62])
        progress = {"knowledge": 0, "run": {"bless": [13] * 8 + [12]}}
        self.assertEqual(rules.battle_skills(1, progress), [(70, 1), (60, 1), (802, 6), (801, 1)])
        self.assertEqual(rules.battle_skills(2, {"knowledge": 0}), [(60, 1)])
        self.assertEqual(rules.all_blessing_skills(2), [(800, 2), (801, 2), (802, 2)])

    # Settling adds the score to the records; score rewards are claimed once.
    def test_settling(self):
        progress = {"knowledge": 10, "history": 500, "claimed": [], "run": run_of(floor=3, score=200)}
        self.assertEqual(rules.settle(progress), 200)
        self.assertEqual((progress["history"], progress["knowledge"], progress["best_floor"]), (500, 210, 3))
        self.assertIsNone(rules.settle(progress))
        self.assertEqual(rules.claim_score_awards(1, progress), [(3, 40)])
        self.assertEqual(rules.claim_score_awards(1, progress), [])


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

    # The recorded kinds, without log lines and the common name prefix.
    def sent(self):
        return [kind.replace("gs2c_activity_minesweeper_", "") for kind, _detail in self.events if kind != "log"]


# The messages and tile battles.
class MessagesTest(unittest.TestCase):
    # A new account during group 2 and a connection with the event.
    def setUp(self):
        STORE.profiles.clear()
        NOW[0] = 500
        RIG.minesweeper_only_magics.return_value = {}
        RIG.minesweeper_all_strategies.return_value = False
        RIG.minesweeper_skip_magics.return_value = []
        self.player, self.router, self.grant, self.progress = Player(), Router(), mock.Mock(), mock.Mock()
        self.arguments = [39, 2, 1]
        self.mine = mine_gate.Minesweeper(self.player, mine_gate.MineServices(
            seer_level=lambda: 1, grant_items=self.grant, battle_args=lambda: self.arguments, team=lambda: [5],
            push_progress=self.progress))
        self.mine.register(self.router)

    # Sends a request for the event and returns what was sent.
    def ask(self, name, **body):
        self.player.events.clear()
        body.setdefault("activity_id", 39)
        prefix = "c2gs_" if name.startswith("minesweeper") else "c2gs_activity_minesweeper_"
        self.assertTrue(self.router.dispatch(Request(prefix + name, 1, 1, body)))
        return self.player.sent()

    # The answer's number.
    def answer(self):
        return next(detail for kind, detail in self.player.events if kind == "reply")["errcode"]

    # Puts a prepared floor on the open tier, tier 3.
    def floor(self, *tiles, **values):
        saved = rules.load("a")
        rules.tier_state(saved, 3)["run"] = run_of(*tiles, **values)
        rules.save("a", saved)

    # Requests without a run, outside the event or for another event are refused.
    def test_refusals(self):
        self.assertEqual(self.ask("open_grid", grid_index=1), ["reply"])
        self.assertEqual(self.answer(), data.REFUSED)
        self.assertEqual(self.ask("open_game", activity_id=5), ["reply"])
        NOW[0] = 50
        self.assertEqual(self.ask("open_game"), ["reply"])
        self.player.account_id = ""
        self.assertEqual(self.ask("open_game"), ["reply"])

    # Each request saves, then sends its updates before or after the answer.
    def test_requests(self):
        self.assertEqual(self.ask("open_game"), ["info", "reply"])
        self.assertEqual(self.ask("open_game"), ["info", "reply"])
        self.floor(tile(1, 3), tile(2, 6, state=0))
        self.assertEqual(self.ask("open_grid", grid_index=2), ["reply"])
        self.assertEqual(self.ask("use_grid", grid_index=1), ["grid_update", "info", "reply"])
        self.assertEqual(self.ask("use_grid", grid_index=1), ["reply"])
        self.assertEqual(self.answer(), data.REFUSED)
        self.assertEqual(self.ask("open_all_grid"), ["reply", "info"])
        self.assertEqual(self.ask("reset_floor"), ["info", "reply"])
        self.assertEqual(self.ask("minesweeper_remove_bless", bless_id=11), ["reply"])
        saved = rules.load("a")
        saved["tiers"]["3"]["run"]["bless"] = [11]
        rules.save("a", saved)
        self.assertEqual(self.ask("minesweeper_remove_bless", bless_id=11), ["info", "reply"])
        self.assertEqual(self.ask("minesweeper_chapter_settlement"), ["reply", "info"])
        self.assertIsNone(rules.load("a")["tiers"]["3"]["run"])
        self.floor(tile(1, 2))
        self.assertEqual(self.ask("use_grid", grid_index=1), ["info", "reply"])

    # Score rewards are given and the tier resent without tiles.
    def test_score_rewards(self):
        saved = rules.load("a")
        rules.tier_state(saved, 3)["history"] = 100
        rules.save("a", saved)
        self.assertEqual(self.ask("score_award_gain"), ["info", "reply"])
        self.grant.assert_called_once_with([(3, 40)], source_system_id=0)
        self.ask("score_award_gain")
        self.assertEqual(self.grant.call_count, 1)

    # A tile battle takes effect only when its result screen is confirmed without replaying.
    def test_tile_battle(self):
        self.floor(tile(1, 6))
        for confirmed, again in ((False, False), (True, True)):
            self.mine.battle_result(900, {"tower_id": 9}, 10, None, 0, 0, None)
            self.mine.settle_battle(confirmed, again)
        self.mine.battle_result(900, {"tower_id": 9}, 10, None, 0, 0, None)
        self.mine.forget_battle()
        self.mine.settle_battle(True, False)
        self.assertEqual(rules.load("a")["tiers"]["3"]["run"]["grids"][0]["grid_id"], 6)
        self.player.events.clear()
        self.mine.battle_result(900, {"tower_id": 9}, 10, None, 0, 0, None)
        self.mine.settle_battle(True, False)
        self.assertEqual(self.player.sent(), ["grid_update", "info"])
        self.mine.battle_result(900, {"tower_id": 9}, 10, None, 0, 0, None)
        self.mine.settle_battle(True, False)    # the tile no longer holds a battle
        self.assertEqual(self.progress.call_count, 5)

    # Battles with missing numbers, a failed result screen or no run change nothing.
    def test_battle_failures(self):
        self.floor(tile(1, 6))
        self.arguments = [39]
        self.progress.side_effect = RuntimeError("gone")
        self.mine.battle_result(900, {"tower_id": 9}, 10, None, 0, 0, None)
        self.assertIn("failed", self.player.events[0][1])
        self.mine.settle_battle(True, False)
        self.arguments = [39, 2, 1]
        self.mine.battle_result(900, {"tower_id": 9}, 10, None, 0, 0, None)
        STORE.profiles.clear()
        self.mine.settle_battle(True, False)
        self.assertEqual(STORE.profiles["a"], {})

    # Battle skills come from the run, as the developer switches change them.
    def test_battle_skills(self):
        self.assertEqual(self.mine.battle_skills(), [])
        self.floor(bless=[13])
        self.assertEqual(self.mine.battle_skills(), [(71, 1), (60, 1), (802, 1)])
        RIG.minesweeper_all_strategies.return_value = True
        RIG.minesweeper_skip_magics.return_value = [71]
        self.assertEqual(self.mine.battle_skills(), [(60, 1), (802, 1), (800, 2), (801, 2)])
        RIG.minesweeper_only_magics.return_value = {5: 3}
        self.assertEqual(self.mine.battle_skills(), [(5, 3)])

    # Screen updates log errors instead of raising, and send nothing for no change.
    def test_push_errors(self):
        self.mine.push_tiles(1, [])
        self.assertEqual(self.player.events, [])
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.mine.push_info()
        self.mine.push_tiles(1, [tile(1, 3)])
        self.assertEqual(sum("failed" in text for _kind, text in self.player.events), 2)


if __name__ == "__main__":
    unittest.main()
