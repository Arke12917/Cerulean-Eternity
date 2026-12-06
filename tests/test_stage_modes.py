# Tests of the Head Librarian, Echoes boss and character tutorial modes, with made-up tables.

import unittest
from unittest import mock

import support
from core.router import Request, Router

NOW = [100 * 86400]    # the stand-in clock
# The made-up tables. Head Librarian: group 1 has episodes 1 and 2, group 5 episode 3, which starts in room 13.
TABLES = {
    "linear_episodes": {1: (101, 1, 1, 5101, "Normal"), 2: (102, 1, 2, 5102, "Hard"), 3: (103, 5, 1, 5103, "Hard")},
    "linear_star_conditions": {101: [(31, 1, 0), (32, 11, 0), (33, 4, 60), (34, 4, 30)]},
    "linear_star_awards": {3: [(500, 1)], 6: [(500, 2)]},
    "boss_fight_ep": {episode: (200000 + 10000 + rank, 300 + rank, 400 + rank, "D%d" % rank, rank > 3)
                      for rank, episode in enumerate((11, 12, 13, 14, 15), 1)},
    "buddy_teach_cfg": {700: (9, [(901, 902), (903, 904)], 1, None), 701: (8, [(801, 802)], 3, 5)},
    "buddy_teach_points": {700: 2, 701: 1},
}


# Stands in for state_store: progress, claims and times.
class Store(support.ProfileStore):
    # A new account that cleared the story stage opening group 1.
    def reset(self):
        self.linear, self.claims, self.finished, self.times, self.teach, self.daily = {}, [], [26], {}, {}, set()

    # Head Librarian progress.
    def get_linear_progress(self, account):
        return self.linear

    # Records a result.
    def mark_linear_result(self, account, episode, stars, passed):
        self.linear[str(episode)] = {"star": stars, "passed": passed}

    # Claimed star rewards.
    def get_linear_star_claims(self, account):
        return list(self.claims)

    # Claims one.
    def mark_linear_star_claim(self, account, star):
        self.claims.append(star)

    # Finished story stages.
    def get_finished_node_ids(self, account):
        return list(self.finished)

    # Boss best times.
    def get_boss_fight_pass_times(self, account):
        return dict(self.times)

    # Saves a boss time.
    def mark_boss_fight_pass_time(self, account, episode, seconds, squad=None):
        self.times[str(episode)] = seconds
        self.squad = squad

    # Pays a daily reward once.
    def grant_res_daily(self, account, key, day, item, count):
        if key in self.daily:
            return False
        self.daily.add(key)
        return True

    # Tutorial floors passed.
    def get_buddy_teach_progress(self, account):
        return dict(self.teach)

    # Records a tutorial floor.
    def mark_buddy_teach_floor(self, account, tutorial, floor):
        self.teach[str(tutorial)] = max(self.teach.get(str(tutorial), 0), floor)


STORE = Store()    # the saved account
STORE.reset()
DIFFICULTY = [2]    # the co-op difficulty on record
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub("gamedata", table=TABLES.__getitem__), "state_store": STORE,
    "clock": support.stub("clock", time=lambda: NOW[0]),
    "features.coop.war": support.stub("war", war_difficulty=lambda account: DIFFICULTY[0]),
    "features.roster.potential_toggle": support.stub("potential_toggle", active_count=lambda account, character: 3),
    "core.daily_reset": support.stub("core.daily_reset", day_index=lambda now: now // 86400)}
# Modules rebuilt around the stand-ins, and forgotten again so other tests do not find them.
MODULES = ["core.daily_reset"] + ["features.%s.%s" % (feature, name)
                                  for feature in ("head_librarian", "boss_challenge", "character_tutorial")
                                  for name in ("data", "gate")]
support.forget(*MODULES)
librarian_gate = support.import_with("features.head_librarian.gate", STUBS)    # Head Librarian
boss_gate = support.import_with("features.boss_challenge.gate", STUBS)    # Echoes bosses
tutorial_gate = support.import_with("features.character_tutorial.gate", STUBS)    # character tutorials
support.forget(*MODULES)
librarian, bosses, tutorial = librarian_gate.data, boss_gate.data, tutorial_gate.data    # their tables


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


# Shared setup.
class ModeTest(unittest.TestCase):
    # A new account and a connection whose services are recorded.
    def setUp(self):
        STORE.reset()
        DIFFICULTY[0] = 2
        self.player, self.router = Player(), Router()
        record = lambda what: lambda *args, **kwargs: self.player.push(what, (args, kwargs))
        self.progress = record("progress")
        self.librarian = librarian_gate.HeadLibrarian(self.player, librarian_gate.LibrarianServices(
            meets_star=lambda goal, elapsed, died, blows, counts: goal["task_type"] != 11 or not died,
            push_progress=lambda *args, **kwargs: self.progress(*args, **kwargs)))
        self.bosses = boss_gate.BossChallenge(self.player, boss_gate.BossServices(
            push_progress=lambda *args, **kwargs: self.progress(*args, **kwargs), team=lambda: [{"buddy_id": 5}],
            push_resources=record("resources"), push_resource=record("resource")))
        self.tutorial = tutorial_gate.CharacterTutorial(self.player,
                                                        lambda *args, **kwargs: self.progress(*args, **kwargs),
                                                        lambda: 0)
        for feature in (self.librarian, self.bosses, self.tutorial):
            feature.register(self.router)

    # Sends one request and returns what was sent.
    def ask(self, name, body=None, session=1):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, session, 1, body)))
        return self.player.sent()


# Head Librarian.
class LibrarianTest(ModeTest):
    # Stages get their room, group and star goals; star rewards run through each group's three.
    def test_tables(self):
        self.assertEqual((librarian.STAGES[103]["room_num"], librarian.STAGES[101]["pre_id"]), (13, None))
        self.assertEqual(librarian.STAGES[102]["pre_id"], 1)
        self.assertEqual((librarian.STAR_REWARDS[1], librarian.STAR_REWARDS[5]), ((1, 3), (2, 6)))

    # Episodes open with their group's story stage and the episode before.
    def test_list(self):
        self.librarian.push_list()
        listed = self.player.first("gs2c_linear_list")["linears"]
        self.assertEqual([(e["condition_open"], e["front_open"]) for e in listed],
                         [(True, True), (True, False), (False, True)])
        STORE.finished, STORE.claims = [], ["1"]
        self.player.events.clear()
        with mock.patch.object(librarian, "UNLOCK_ALL_GROUPS", True):
            self.librarian.push_list()
        self.assertEqual(self.player.first("gs2c_linear_list")["finish_star_ids"], [1])
        self.assertTrue(self.player.first("gs2c_linear_list")["linears"][2]["condition_open"])

    # A win records the first three star goals, sends the result, this episode and the next in its group.
    def test_finish(self):
        self.librarian.finish(101, 20.0, died_hero_count=1)
        self.assertEqual(self.player.sent(), ["progress", "gs2c_linear_update", "gs2c_linear_update"])
        self.assertEqual(STORE.linear["1"], {"star": 0b101, "passed": True})
        self.player.events.clear()
        self.librarian.finish(102)
        self.assertEqual(self.player.sent(), ["progress", "gs2c_linear_update"])
        self.player.events.clear()
        self.librarian.finish(9)
        self.assertEqual(self.player.sent(), [])
        self.player.account_id = ""
        self.progress = mock.Mock(side_effect=RuntimeError("gone"))
        self.librarian.finish(103, 1.0)
        self.assertEqual(self.player.sent(), ["gs2c_linear_update"])

    # A star reward is shown the first time only, when the game waits for an answer.
    def test_star_rewards(self):
        self.assertEqual(self.ask("c2gs_linear_gain_star_award", {"star_id": 2}),
                         ["gs2c_award_record", "reply"])
        self.assertEqual(self.player.first("gs2c_award_record")["award_list"][0]["id"], 500)
        self.assertEqual(self.ask("c2gs_linear_gain_star_award", {"star_id": 2}), ["reply"])
        self.assertEqual(self.ask("c2gs_linear_gain_star_award", {"star_id": 3}), ["reply"])
        self.assertEqual(self.ask("c2gs_linear_gain_star_award", {"star_id": 5}, session=None), ["reply"])
        self.assertEqual(self.ask("c2gs_linear_gain_star_award"), ["reply"])
        with mock.patch.object(STORE, "get_linear_star_claims", side_effect=RuntimeError("gone")):
            self.assertEqual(self.ask("c2gs_linear_gain_star_award", {"star_id": 4}),
                             ["gs2c_award_record", "reply"])
        self.assertEqual(self.ask("c2gs_linear_remove_tip", {"id": 1}), ["reply"])

    # The list and an episode log errors instead of raising.
    def test_push_errors(self):
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.librarian.push_list()
        self.librarian.push_episode(1)
        self.assertEqual(sum("failed" in text for _kind, text in self.player.events), 2)


# Echoes bosses.
class BossTest(ModeTest):
    # Bosses group their five episodes; training and co-op fights are marked.
    def test_tables(self):
        self.assertEqual(bosses.CHALLENGES, {1: [11, 12, 13, 14, 15]})
        self.assertEqual((bosses.STAGES[210001]["room_id"], bosses.STAGES[210001]["base_id"]), (40101, 11))
        self.assertTrue(bosses.STAGES[bosses.TRAINING_STAGE]["training"])
        self.assertTrue(bosses.STAGES[20030101]["joint"])

    # The list shows best times, -1 when not cleared.
    def test_list(self):
        STORE.times = {"12": 40}
        self.bosses.push_list()
        times = [e["pass_time"] for e in self.player.first("gs2c_boss_fight_list")["boss_fights"][0]["boss_fight_episodes"]]
        self.assertEqual(times, [-1, 40, -1, -1, -1])
        self.assertEqual(self.ask("c2gs_read_boss_fight_reset_data"), ["reply"])
        self.player.account_id = ""
        self.assertEqual(self.bosses._best_times(), {})

    # A boss win saves the time and squad with potentials, then sends the result and the boss.
    def test_boss_win(self):
        self.bosses.finish(210002, 12.6)
        self.assertEqual(self.player.sent(), ["progress", "gs2c_boss_fight_update"])
        self.assertEqual((STORE.times, STORE.squad), ({"12": 13}, [{"buddy_id": 5, "pot": 3}]))
        self.progress = mock.Mock(side_effect=RuntimeError("gone"))
        with mock.patch.object(boss_gate.potential_toggle, "active_count", side_effect=RuntimeError("gone")):
            self.bosses.finish(210003, 5)
        self.assertIsNone(STORE.squad)
        self.player.account_id = ""
        self.bosses.finish(210004, 5)
        self.assertNotIn("14", STORE.times)

    # Training and unknown stages record nothing.
    def test_nothing_recorded(self):
        for stage in (bosses.TRAINING_STAGE, 1):
            self.bosses.finish(stage, 5)
        self.assertEqual(self.player.sent(), [])

    # A co-op win pays the day's reward once per difficulty; losses and unknown difficulties pay nothing.
    def test_joint(self):
        self.bosses.finish(20030101, 5, won=True)
        self.assertEqual(self.player.sent(), ["resources", "resource", "progress"])
        self.assertEqual(self.bosses.joint_awards, [{"id": 37, "count": 3, "uuid": 0}])
        self.bosses.finish(20030101, 5, won=True)
        self.assertIsNone(self.bosses.joint_awards)
        DIFFICULTY[0] = 9
        self.bosses.finish(20030101, 5, won=True)
        self.bosses.finish(20030101, 5, won=False)
        self.assertIsNone(self.bosses.joint_awards)
        with mock.patch.object(boss_gate.coop_war, "war_difficulty", side_effect=RuntimeError("gone")):
            self.bosses.finish(20030101, 5, won=True)
        self.assertIn("joint", " ".join(str(detail) for _kind, detail in self.player.events))

    # The list and a boss log errors instead of raising.
    def test_push_errors(self):
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.bosses.push_list()
        self.bosses.push_boss(1)
        self.assertEqual(sum("failed" in text for _kind, text in self.player.events), 2)


# Character tutorials.
class TutorialTest(ModeTest):
    # A start takes a picked floor within the tutorial, else floor 1; the tower lists each lesson.
    def test_start_and_tower(self):
        for wanted, floor in ((2, 2), (3, 1), ("2", 1), (None, 1)):
            self.tutorial.start(700, wanted)
            self.assertEqual(self.tutorial.floor, floor, wanted)
        self.tutorial.floor = 9
        body = self.tutorial.tower_info(700, 9)
        self.assertEqual((body["cur_floor_idx"], body["tower_uuid"], len(body["floor_list"])), (2, 1, 2))
        self.assertEqual(body["floor_list"][1]["room_tbl"][0]["room_id"], 904)

    # A cleared floor is saved and sends the result, then moves on; only the last floor completes.
    def test_floors(self):
        pushed = []
        self.progress = lambda *args, **kwargs: pushed.append(kwargs["point_win_result"])
        self.tutorial.floor_cleared(700, 1)
        self.tutorial.floor_cleared(700, 2)
        self.assertEqual((pushed, self.tutorial.floor, STORE.teach), ([False, True], 2, {"700": 2}))
        self.assertEqual(self.player.first("gs2c_buddy_teach_data")["buddy_teach_data"]["pass_floor_idx"], 1)
        self.player.events.clear()
        self.tutorial.floor_cleared(5, 1)
        self.assertEqual(self.player.sent(), [])
        self.player.account_id = ""
        self.progress = mock.Mock(side_effect=RuntimeError("gone"))
        self.tutorial.floor_cleared(701, 1)
        self.assertEqual(self.player.sent(), ["gs2c_buddy_teach_data"])

    # The list shows every tutorial's floors passed, and the floor settlement answers with no rewards.
    def test_list_and_settlement(self):
        STORE.teach = {"700": 1}
        self.tutorial.push_list()
        listed = self.player.first("gs2c_buddy_teach_list")["buddy_teach_list"]
        self.assertEqual([item["pass_floor_idx"] for item in listed], [1, 0])
        self.assertEqual(self.ask("c2gs_buddy_teach_floor_settlement"), ["reply"])
        self.assertEqual(self.player.first("reply"), {"errcode": 0, "award_list": []})
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.player.events.clear()
        self.tutorial.push_list()
        self.tutorial.push_tutorial(700, 1)
        self.assertEqual(sum("failed" in text for _kind, text in self.player.events), 2)


if __name__ == "__main__":
    unittest.main()
