# Tests of achievements (features/achievements): every progress check, claims and the server side, with made-up goals.

import os
import sys
import unittest
from unittest import mock

import support
from core import task_states
from core.router import Request, Router

# One goal for every condition type: type -> (parameters, the progress expected from the made-up account below).
GOALS = {
    1008: ([], 12), 1016: ([1, 7], 1), 1024: ([5], 1024), 1026: ([500, 90], 1), 1027: ([9], 33), 1028: ([500], 1),
    1032: ([3], 1), 1035: ([2], 1), 1036: ([1], 1), 1051: ([], 1), 1062: ([8], 2), 1063: ([], 1), 1064: ([], 1),
    1067: ([], 2), 1068: ([], 1), 1069: ([], 1), 1070: ([], 1), 1074: ([1], 9), 1075: ([], 1), 1076: ([4], 1),
    1078: ([0, 4], 1), 1083: ([5], 1083), 1086: ([2, 3], 1), 1087: ([0, 0, 4], 1), 1088: ([500, 2], 1),
    1089: ([], 1), 1090: ([], 1), 1102: ([5], 1102), 1118: ([2], 3), 1124: ([1], 800), 1126: ([], 15), 1127: ([], 1),
    1132: ([3], 4), 1134: ([], 6), 1140: ([], 50), 1142: ([5], 1), 1143: ([1], 1), 1144: ([1, 2, 0], 2),
    1145: ([5], 1), 1146: ([], 2), 1147: ([], 2), 1148: ([4], 1), 1149: ([], 1), 1150: ([0], 4), 1151: ([], 2),
    1152: ([4], 1), 1153: ([5], 1153), 1154: ([], 1), 1155: ([], 1), 1156: ([], 1), 1157: ([10], 1),
    1158: ([4], 1), 1159: ([3], 1), 1160: ([2], 1), 1161: ([1], 1), 1162: ([4, 9], 1),
}
COUNTS = ["first5", "ten_same", "hero_deaths", "unscathed_4", "kills_by_kind_4", "unscathed_room_4", "assist_borrowed",
          "merge", "mat_1", "mat_2", "gift_sent", "factory_4", "tome_frag_activate", "tome_seg_upgrade", "tome_lost",
          "tomeclear_1157_10", "tome_task_lv_4", "tomeclear_1159_3", "tomeclear_1160_2", "tome_maxfrag_runs",
          "unhit_9_4"]    # every saved count the goals read, each set to 1


# Goal number `index` of condition type `kind`; goals 1 and 2 form group 1, goal 3 is character 5's group.
def goal(index, kind, params, value=1, group=9, award=()):
    return {"group": group, "task": 4000 + index, "cond": 7000 + index, "type": kind, "params": params,
            "value": value, "award": [list(item) for item in award]}


ACHIEVEMENTS = {str(i): goal(i, kind, GOALS[kind][0]) for i, kind in enumerate(sorted(GOALS), 100)}    # one per check
ACHIEVEMENTS["1"] = goal(1, 1127, [], group=1, award=[(940001, 1)])         # done: a business card
ACHIEVEMENTS["2"] = goal(2, 1127, [], value=99, group=1, award=[(3, 10)])    # not done
ACHIEVEMENTS["3"] = goal(3, 9999, [], group=2)                               # a condition without a check
TABLES = {    # the made-up data files, by name
    "achievements.json": {
        "groups": {"1": {"unlock_buddy": 0, "progress": [101, 102, 0, 0]}, "2": {"unlock_buddy": 5, "progress": [0]},
                   "9": {"unlock_buddy": 99, "progress": []}},
        "achievements": ACHIEVEMENTS,
        "progress": {"101": {"group": 1, "need": 1, "award": [[910001, 1], [3, 5]]},
                     "102": {"group": 1, "need": 2, "award": [[910002, 1]]}}},
    "episode_box_groups.json": {"_comment": "chest -> group", "7": 70, "8": 80},
    "episode_box_node_groups.json": {"episode_groups": {"1": [70]}},
}


# Stands in for state_store: an account that satisfies every goal once.
class Store(support.ProfileStore):
    # Nothing saved yet.
    def __init__(self):
        super().__init__()
        self.saved = {}    # account -> its saved achievement state

    # The saved achievement state, copied as the real store does.
    def get_achievements(self, account):
        return {key: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                for key, v in self.saved.get(account, {}).items()}

    # Saves the achievement state.
    def set_achievements(self, account, state):
        self.saved[account] = state

    # The account owns character 1 only.
    def list_owned_buddy_ids(self, account):
        return [1]

    # Character 1 is fully raised.
    def get_buddy_progress(self, account, character):
        return {"lv": 90, "advance": 7, "break_lv": 3}

    # Chest 7 is open.
    def get_opened_box_ids(self, account):
        return [7]

    # One fully raised weapon.
    def list_instances(self, account):
        return {1: {"weapon_id": 500, "lv": 90, "break_lv": 2, "advance": 2}}

    # One Ancient Mark of quality 4.
    def get_puzzles(self, account):
        return {1: {"quality": 4}}

    # Building 3 is level 4.
    def get_building_levels(self, account):
        return {3: 4}

    # Six mark upgrades.
    def get_puzzle_upgrade_count(self, account):
        return 6

    # 33 of any item spent.
    def get_res_spent(self, account, item):
        return 33

    # Each of the character's two skills.
    def get_skill_progress(self, account, character, skill):
        return {"lv": {1: 4, 2: 5}[skill]}

    # Affection 5.
    def get_buddy_favor(self, account, character):
        return {"favor_lv": 5}

    # Three compendium entries of kind 2.
    def get_curse_illustrated(self, account):
        return {2: [1, 2, 3]}


STORE = Store()    # the saved accounts
NOW = [1000]       # the stand-in clock's time
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: TABLES[os.path.basename(path)])    # the tables
# Stands in for the outfit rules: a test account owns every outfit, any other the default and its saved ones.
OUTFITS = support.stub("outfits", buddy_outfits=lambda profile, record: (
    list(record["all_fashions"]) if profile.get("gm_roster")
    else [record["fashion_id"]] + [f for f in record["all_fashions"] if f != record["fashion_id"] and f in profile.get("owned_fashion_ids", [])]))
STUBS = {"gamedata": GAMEDATA, "state_store": STORE, "clock": support.stub("clock", time=lambda: NOW[0]),
         "features.wardrobe.outfits": OUTFITS}    # stand-ins
MODULES = ["features.achievements." + name for name in ("data", "checks", "rules", "gate")]    # rebuilt with the tables
support.forget(*MODULES)
gate_module = support.import_with("features.achievements.gate", STUBS)    # imports the rules, checks and tables
rules = gate_module.rules    # the rules the gate uses
checks = sys.modules["features.achievements.checks"]    # the progress checks
support.forget(*MODULES)    # other tests stand in for the achievements, so they must not find these modules
# What the checks ask the rest of the server.
LOOKUPS = rules.Lookups(
    seer_level=lambda: 12, character_catalog={1: {"fashion_id": 1, "all_fashions": [1, 2, 3], "skills": [1, 2]}},
    weapon_catalog={500: {"quality": 5}}, combat_power=lambda character: 800,
    dispatch_total=lambda kind: 1, newbie_condition=lambda task: (task["type"], True), owned_pictures=lambda: [1, 2])


# A context for account "a" with every saved count at 1.
def context():
    counts = {name: 1 for name in COUNTS}
    counts.update(bp_d=2, spent_4=5)
    return rules.Context("a", LOOKUPS, counts)


# Stands in the modules that checks import when they run.
def lazy_modules():
    import features.battle_pass
    import features.retrieval
    import features.multiverse
    weekly = support.stub("rules", load=lambda account: {"pvp": {}}, fixed_stars=lambda saved, stage: [1, 2, 3],
                          best_cycle_stars=lambda pvp: 15)
    quests = support.stub("rules", period_of=lambda task: "d", DAILY="d")
    draws = support.stub("rules", load=lambda account: {}, total_draws=lambda state: 50)
    return [mock.patch.object(features.multiverse, "rules", weekly, create=True),
            mock.patch.object(features.battle_pass, "rules", quests, create=True),
            mock.patch.object(features.retrieval, "rules", draws, create=True)]


# Runs every test with those modules in place.
class Base(unittest.TestCase):
    # A new account, cold caches and the stand-in modules.
    def setUp(self):
        STORE.saved.clear()
        STORE.profiles.clear()
        STORE.profiles["a"] = {"assist_buddy_list": [1], "building": {"clue_next_uuid": 3}, "friend_list": {"11": 5, "12": 6},
                                "owned_fashion_ids": [2]}
        rules.Context._power_cache.clear()
        for patcher in lazy_modules():
            patcher.start()
            self.addCleanup(patcher.stop)


# The checks.
class ChecksTest(Base):
    # Every condition type has a check, and each gives the expected progress.
    def test_every_check(self):
        self.assertEqual(set(rules.CHECKS), set(GOALS))
        ctx = context()
        for kind, (params, expected) in GOALS.items():
            got = rules.progress_of(ctx, {"type": kind, "params": params, "value": 1})
            self.assertEqual(got, expected, kind)

    # Stamina has its own count; unowned characters count nothing; failing or missing checks count nothing.
    def test_edges(self):
        ctx = context()
        self.assertEqual(rules.progress_of(ctx, {"type": 1027, "params": [4], "value": 1}), 5)
        for kind in (1016, 1074, 1124):
            self.assertEqual(rules.progress_of(ctx, {"type": kind, "params": [2, 7], "value": 1}), 0, kind)
        self.assertEqual(rules.progress_of(ctx, {"type": 1026, "params": [], "value": 1}), 0)
        self.assertEqual(rules.progress_of(ctx, {"type": 9999, "params": [], "value": 1}), 0)
        self.assertEqual(rules.UNTRACKED, [9999])
        self.assertEqual((rules.chapter_box_ids(1), rules.chapter_box_ids(2)), ({7}, set()))

    # Power is reused for a short while, then worked out again.
    def test_power_cache(self):
        calls = []
        lookups = LOOKUPS._replace(combat_power=lambda character: calls.append(character) or 5)
        rules.Context("a", lookups, {}).power(1)
        rules.Context("a", lookups, {}).power(1)
        NOW[0] += checks.POWER_CACHE_SECONDS
        rules.Context("a", lookups, {}).power(1)
        self.assertEqual(len(calls), 2)


# Saved state and claims.
class RulesTest(Base):
    # Done goals stay done; each reward is claimed once, milestones only when the group has enough.
    def test_claims(self):
        state = rules.load("a")
        state["counters"] = context().counters
        new = rules.detect(state, rules.Context("a", LOOKUPS, state["counters"]), now=5)
        self.assertIn(4001, new)
        self.assertNotIn(4002, new)
        self.assertEqual(rules.detect(state, context()), [])
        self.assertEqual(rules.claim_task(state, 4002), (rules.REFUSED, []))
        self.assertEqual(rules.claim_task(state, 4001), (rules.OK, [(940001, 1)]))
        self.assertEqual(rules.claim_task(state, 4001), (rules.REFUSED, []))
        self.assertEqual(rules.claim_progress(state, 102), (rules.NOT_REACHED, []))
        self.assertEqual(rules.claim_progress(state, 101), (rules.OK, [(910001, 1), (3, 5)]))
        self.assertEqual(rules.claim_progress(state, 101), (rules.REFUSED, []))
        row = rules.group_entry(state, 1)["progress_task"]
        self.assertEqual([cell["state"] for cell in row], [2, 0, 0, 0])
        self.assertEqual((row[0]["finish_time"], row[2]["id"]), (NOW[0], 0))
        done = rules.task_entry(state, context(), rules.ACH_BY_TASK[4001])
        self.assertEqual((done["state"], done["progress"][0]["progress"]), (task_states.CLAIMED, 1))
        self.assertEqual(len(rules.task_entries(state, context())), len(rules.ACHS))

    # Titles and cards are collections: recorded once, not given as items, and owned only once earned.
    def test_cosmetics(self):
        state = rules.load("a")
        items = [(910001, 1), (940001, 1), (3, 5)]
        self.assertEqual(rules.grant_cosmetics(state, items), ([910001], [940001]))
        self.assertEqual(rules.grant_cosmetics(state, items), ([], []))
        self.assertEqual(rules.grantable(items), [(3, 5)])
        self.assertEqual(rules.owned_titles(state, [910001, 910002, 910099]), [910001, 910099])
        self.assertEqual(rules.owned_cards(rules.load("b"), [940001, 949000]), [949000])

    # Groups of characters show once owned; counts, first draws and ids.
    def test_bookkeeping(self):
        self.assertEqual(rules.unlocked_groups(context()), [1])
        rules.bump("a", "merge", 2)
        rules.bump("a", "merge")
        self.assertEqual(rules.load("a")["counters"]["merge"], 3)
        self.assertEqual((rules.note_first_draw("a", 7), rules.note_first_draw("a", 7)), (True, False))
        self.assertEqual((rules.is_task(4001), rules.is_task(1), rules.is_progress(101)), (True, False, True))

    # A cleared Tome run counts each goal its statistics reach, and all completed fragments once.
    def test_tome_clear(self):
        keys = rules.tome_clear_keys({"dust": 10, "groups": [3], "rare": 1, "maxfrag": 2})
        self.assertEqual(sorted(keys), ["tome_maxfrag_runs", "tomeclear_1157_10", "tomeclear_1159_3"])

    # Battle pass quests count once per day and week; point tasks do not count.
    def test_battle_pass_quests(self):
        states = {1: task_states.CLAIMABLE, 2: task_states.IN_PROGRESS, 3: task_states.CLAIMED, 4: task_states.CLAIMABLE}
        battle_pass = support.stub(
            "rules", DAILY="d", WEEKLY="w", DATA={"daily_points": [4], "weekly_points": []},
            load=lambda account: (None, states), day_index=lambda: 1, week_index=lambda: 1,
            task_ids=lambda: [1, 2, 3, 4], period_of=lambda task: "w" if task == 3 else "d",
            state_of=lambda tasks, task: tasks[task])
        import features.battle_pass
        with mock.patch.object(features.battle_pass, "rules", battle_pass, create=True):
            self.assertTrue(rules.note_battle_pass("a"))
            self.assertFalse(rules.note_battle_pass("a", states))
        self.assertEqual((rules.load("a")["counters"]["bp_d"], rules.load("a")["counters"]["bp_w"]), (1, 1))


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "a"              # any logged-in account
    client_channel = "global"     # the English game, the usual case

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


# The server side.
class MessagesTest(Base):
    INFO, TITLE = "gs2c_achievement_info", "gs2c_title_info"    # the two messages sent most

    # A connection whose rewards and pushes are recorded; every saved count at 1.
    def setUp(self):
        super().setUp()
        STORE.saved["a"] = {"counters": context().counters}
        self.player, self.router = Player(), Router()
        services = gate_module.AchievementServices(
            lookups=LOOKUPS, material_kinds={600: 2},
            grant_items=lambda items, **options: self.player.push("grant", items),
            push_task=lambda entry: self.player.push("task", entry["id"]),
            push_business_cards=lambda: self.player.push("cards", None))
        self.achievements = gate_module.Achievements(self.player, services)
        self.achievements.register(self.router)

    # Sends one request and returns what was sent for it.
    def ask(self, name, body=None):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.sent()

    # The screen saves new achievements; milestone claims give items, titles and the milestone before answering.
    def test_screen_and_milestones(self):
        self.assertEqual(self.ask("c2gs_achievement_list"), ["reply"])
        self.assertIn("4001", STORE.saved["a"]["done"])
        self.assertEqual(self.ask("c2gs_achievement_get_award", {"id": 101}), ["grant", self.TITLE, self.INFO, "reply"])
        self.assertEqual(self.ask("c2gs_achievement_get_award"), ["reply"])
        self.assertEqual(self.ask("c2gs_achievement_complete_time"), ["reply"])
        times = self.player.events[0][1]["achievement_complete_time"]
        self.assertEqual([row["task_id"] for row in times], sorted(row["task_id"] for row in times))

    # Before login nothing is read; the answers are empty.
    def test_before_login(self):
        self.player.account_id = ""
        for name in ("c2gs_achievement_list", "c2gs_achievement_get_award", "c2gs_achievement_complete_time"):
            self.assertEqual(self.ask(name), ["reply"], name)
        self.player.events.clear()
        self.achievements.push_progress({1127})
        self.achievements.sync()
        self.assertEqual((self.achievements.task_entries(), self.player.events), ([], []))

    # Task claims give the card, resend the cards and then the claimed tasks.
    def test_task_claims(self):
        self.achievements.claim_tasks([4001, 4002])
        self.assertEqual(self.player.sent(), ["grant", "cards", "task"])

    # A sync sends new achievements and their milestones once, then waits before checking again.
    def test_sync_and_progress(self):
        self.achievements.sync()
        self.assertIn(self.INFO, self.player.sent())
        self.player.events.clear()
        self.achievements.sync()
        self.assertEqual(self.player.events, [])
        self.achievements.push_progress({1127})
        self.assertEqual([detail for kind, detail in self.player.events if kind == "task"], [4002])
        NOW[0] += gate_module.SYNC_INTERVAL
        self.achievements.sync()
        self.assertEqual(len(self.achievements.task_entries()), len(rules.ACHS))

    # Resource stage clears are counted by material kind; unknown stages are not.
    def test_materials(self):
        self.achievements.material_cleared(600, 3)
        self.achievements.material_cleared(601, 3)
        self.assertEqual(STORE.saved["a"]["counters"]["mat_2"], 4)

    # A new character's group is sent; failures anywhere are only logged.
    def test_groups_and_failures(self):
        self.achievements.group_unlocked(5)
        self.assertEqual(self.player.sent(), ["gs2c_achievement_group_unlock"])
        with mock.patch.object(rules, "detect", side_effect=RuntimeError("broken")):
            self.achievements.resync()
        with mock.patch.object(rules, "load", side_effect=RuntimeError("broken")):
            self.achievements.push_progress({1127})
            self.achievements.group_unlocked(5)
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.achievements._push_cosmetics([910001], [])
        self.assertEqual(self.player.sent().count("gs2c_achievement_group_unlock"), 1)


if __name__ == "__main__":
    unittest.main()
