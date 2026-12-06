# Tests of Infinite Multiverse (features/multiverse), with a small made-up season of two rotations.

import unittest
from unittest import mock

import support
from core import task_states
from core.router import Request, Router

DAY = 86400    # seconds in a day, to move the stand-in clock


# A stage's fight data: `kind` is "fixed" or "pvp"; every stage has three star goals.
def point(kind):
    return {"tower_id": 1, "floor_id": 2, "room_num": 1, "room_id": 3, "kind": kind, "fight_type": 11, "scene_logic": "x",
            "time_limit": 100, "star_conditions": [{"id": 1}, {"id": 2}, {"id": 3}]}


WEIGHTS = {"live": 30, "fixed_second": 100, "second": 20}    # the score weights every stage uses here
# Rotation 1 is zone groups 1 and 2, rotation 2 is groups 2 and 1. Stage 14 has no fight data.
TABLE = {
    "points": {str(i): point("fixed" if i < 10 else "pvp") for i in (1, 2, 11, 12, 13, 15, 21, 22)},
    "fixed": [{"pos": 2, "id": 2, "epi_id": 2, "unlock_epi_id": 1, "unlock_epi_star": 1, "unlock_epi_star_num": 2,
               "weights": WEIGHTS, "buff_group": 9},
              {"pos": 1, "id": 1, "epi_id": 1, "unlock_epi_id": 0, "unlock_epi_star": 0, "unlock_epi_star_num": 0,
               "weights": WEIGHTS, "buff_group": 9}],
    "pvp": {
        "summary": {"open_time_abroad": 1000, "condition": {"params": [2]}, "buddy_add_ratio": 5, "change_segment_cnt": 2},
        "groups": {"1": {"episodes": [11, 12, 13, 14, 15], "weights": WEIGHTS, "buff_group": 7},
                   "2": {"episodes": [21, 22], "weights": WEIGHTS, "buff_group": 8}},
        "schedule": {"abroad": {"1": {}, "2": {}}},
        "cycles": [{"groups": [1, 2]}, {"groups": [2, 1]}],
        "row_cycle": {"1": 1, "2": 2},
        "segments": [{"id": 1}, {"id": 2}],
        "segment_server": {"start_segment": 1},
        "fraction_rewards": {"1": [[3, [[3, 10]]], [6, [[3, 20]]]]},
        "tasks": [{"id": 201, "condition": {"id": 1, "type": 1125, "value": 9999}, "award": [[1, 1]]}]},
    "buffs": {"7": [70], "9": [90]},
    "fixed_tasks": [{"id": 101, "condition": {"id": 2, "type": 1119, "value": 2}, "award": [[2, 5]]}],
}
NOW = [1000]    # the stand-in clock's time
STORE = support.ProfileStore()    # stands in for the saved accounts
STORE.get_weekly = lambda account: STORE.load_profile(account).get("weekly", {})
STORE.set_weekly = lambda account, saved: STORE.update_profile(account, weekly=saved)
# What the real modules are replaced with.
STUBS = {"state_store": STORE, "clock": support.stub("clock", time=lambda: NOW[0]),
         "features.roster.potential_toggle": support.stub("potential_toggle", active_count=lambda account, character: 4)}
MODULES = ["features.multiverse.rules", "features.multiverse.gate"]    # rebuilt with the made-up tables
support.forget(*MODULES)
gate_module = support.import_with("features.multiverse.gate", STUBS, json_data=TABLE)    # tested with the rules
rules = gate_module.rules    # the rules the gate uses
support.forget(*MODULES)    # other tests stand in for the mode, so they must not find these modules


# A new account in the first week.
def new_save():
    STORE.profiles.clear()
    NOW[0] = 1000
    return rules.load("a")


# The tables and calendar.
class TablesTest(unittest.TestCase):
    # Routes keep the stage data the server needs; the rotation table starts over.
    def test_routes_and_calendar(self):
        self.assertEqual(rules.routes()[11]["weekly_kind"], "pvp")
        self.assertTrue(rules.is_weekly_point(11))
        self.assertEqual((rules.current_period(1000), rules.current_period(1000 + 7 * DAY), rules.current_period(0)), (1, 2, 1))
        self.assertEqual([rules.cycle_for_period(period) for period in (1, 2, 3)], [1, 2, 1])
        self.assertEqual(rules.period_groups(2), [2, 1])
        self.assertEqual(rules.period_window(2), (1000 + 7 * DAY, 1000 + 14 * DAY))
        self.assertEqual((rules.stage_code(2, 1), rules.decode_stage(21)), (21, (2, 1)))
        for bad in (0, 13, 31, "x", None):
            self.assertEqual(rules.decode_stage(bad), (None, None), bad)

    # Stage data comes from the stage's row or its zone group.
    def test_stage_data(self):
        self.assertEqual((rules.weights_of(1), rules.weights_of(11), rules.weights_of(99)), (WEIGHTS, WEIGHTS, None))
        self.assertEqual((rules.buff_ids(1), rules.buff_ids(11), rules.buff_ids(21), rules.buff_ids(99)), ([90], [70], [], []))
        loss = rules.fractions(WEIGHTS, False, 1, 100, 1.0)
        self.assertEqual(rules.total(loss), 0)
        win = rules.fractions(WEIGHTS, True, 45, 100, 1.5)
        self.assertEqual((win["buddy_hp_ratio_fraction"], win["second_fraction"]), (3000, 210))
        self.assertEqual(rules.fractions(WEIGHTS, True, 45, None, 0.5)["second_fraction"], 100)


# Saves, stars and rewards.
class RulesTest(unittest.TestCase):
    # A new account in the first week.
    def setUp(self):
        self.saved = new_save()
        rules.ensure_period(self.saved)

    # Old saves keyed by zone or by row become rotation codes; records that meet are merged.
    def test_old_saves(self):
        STORE.profiles["a"] = {"weekly": {"pvp": {"period": 2, "stages": {
            "1": {"eps": {"11": {"score": 5, "stars": [1]}}}, "21": {"eps": {"11": {"score": 9, "stars": [2]}}, "team": [1]},
            "99": {}, "13": {}}}}}
        saved = rules.load("a")
        self.assertEqual(list(saved["pvp"]["stages"]), ["21"])
        merged = saved["pvp"]["stages"]["21"]
        self.assertEqual((merged["eps"]["11"], merged["team"]), ({"score": 9, "stars": [1, 2]}, [1]))
        self.assertEqual(rules.board_entry({"weekly": {"pvp": {"period": 1, "stages": {"1": {"eps": {}}}}}}, 1)["stars"], 0)

    # A new week clears Core Area results but remembers each stage's best stars.
    def test_new_week(self):
        self.assertFalse(rules.ensure_period(self.saved))
        rules.record_result(self.saved, 11, 10, [1, 2, 3])
        NOW[0] += 7 * DAY
        self.assertTrue(rules.ensure_period(self.saved))
        record = self.saved["pvp"]["stages"]["11"]
        self.assertEqual((record["eps"], record["history_max_star"], self.saved["pvp"]["periods_max_star"]), ({}, 3, 0))
        self.assertEqual(rules.open_reach(record, [11, 12, 13, 14, 15]), 2)
        self.assertEqual(rules.open_reach({"eps": {"12": {"stars": [1]}}, "history_max_star": 99}, [11, 12, 13, 14, 15]), 5)

    # Peripheral rows unlock with the previous stage's stars; the Core Area with its unlock stage.
    def test_unlocks(self):
        second = rules.FIXED[1]
        self.assertTrue(rules.is_locked(self.saved, second))
        rules.record_result(self.saved, 1, 5, [2, 3])
        self.assertTrue(rules.is_locked(self.saved, second))
        result = rules.record_result(self.saved, 1, 3, [1])
        self.assertEqual((result["new_stars"], result["best"], rules.is_locked(self.saved, second)), ([1], False, False))
        self.assertFalse(rules.pvp_unlocked(self.saved))
        rules.record_result(self.saved, 2, 5, [1])
        self.assertEqual((rules.pvp_unlocked(self.saved), rules.total_fixed_stars(self.saved)), (True, 4))
        self.assertEqual(rules.fixed_rows(self.saved)[0]["star_map"], [1, 2, 3])

    # Core Area wins go to the named stage or this week's, fill early stages and keep the best time and potential.
    def test_core_wins(self):
        rules.set_formation(self.saved, 11, [{"buddy_id": 5, "buddy_pos": 2}, {"buddy_id": 0, "buddy_pos": 1}])
        result = rules.record_result(self.saved, 13, 10, [1], elapsed=30.4, potential_of=lambda c: 4)
        self.assertEqual((result["stage"], result["filled"]), (11, [11, 12]))
        self.assertNotIn("pot", self.saved["pvp"]["stages"]["11"])
        self.assertEqual(rules.record_result(self.saved, 15, 5, [1], elapsed=20, potential_of=lambda c: 4)["filled"], [])
        record = self.saved["pvp"]["stages"]["11"]
        self.assertEqual((record["pot"], record["eps"]["15"]["time"]), ({"5": 4}, 20))
        rules.record_result(self.saved, 15, 5, [1], elapsed=50)
        self.assertEqual(record["eps"]["15"]["time"], 20)
        self.assertEqual(rules.record_result(self.saved, 21, 5, [1], stage_code_hint=21)["stage"], 21)
        with mock.patch.object(rules, "locate_current", return_value=None):
            self.assertIsNone(rules.record_result(self.saved, 22, 5, [1])["stage"])
        self.assertIsNone(rules.locate(11, 99))
        self.assertIsNone(rules.locate(0, 11))

    # The board counts a rotation's stars, adds both bosses' times and lists the squads with recorded potential.
    def test_board(self):
        rules.set_formation(self.saved, 11, [{"buddy_id": 5, "buddy_pos": 1}])
        rules.record_result(self.saved, 15, 5, [1, 2], elapsed=20, potential_of=lambda c: 3)
        entry = rules.board_entry({"weekly": self.saved}, 1)
        self.assertEqual((entry["boss_time"], entry["squad"]), (None, [{"buddy_id": 5, "pot": 3}]))
        rules.record_result(self.saved, 22, 5, [1], stage_code_hint=12, elapsed=5)
        self.assertEqual(rules.board_entry({"weekly": self.saved}, 1)["boss_time"], 25)
        self.assertEqual(rules.rank_value({"weekly": self.saved}), 10)
        self.assertEqual(rules.rank_value({}), 0)
        self.assertEqual((rules.total_stars(self.saved["pvp"]), rules.best_cycle_score(self.saved["pvp"])),
                         (6, 10))    # 2 in zone 1; zone 2 has 3 filled + 1

    # Squads and resets work only on real stage codes.
    def test_squads(self):
        self.assertFalse(rules.set_formation(self.saved, 0, []))
        self.assertTrue(rules.set_formation(self.saved, 11, None))
        self.saved["pvp"]["stages"]["11"]["pot"] = {}
        self.assertTrue(rules.reset_stage(self.saved, 11))
        self.assertNotIn("pot", self.saved["pvp"]["stages"]["11"])
        self.assertFalse(rules.reset_stage(self.saved, "x"))

    # Weekly star rewards need the stars, once each.
    def test_week_rewards(self):
        self.assertEqual(rules.claim_period_reward(self.saved, 4), (rules.UNKNOWN, []))
        self.assertEqual(rules.claim_period_reward(self.saved, 3), (rules.NOT_REACHED, []))
        self.assertEqual(rules.claim_all_period_rewards(self.saved), (rules.NOT_READY, []))
        self.saved["pvp"]["periods_max_star"] = 6
        self.assertEqual(rules.claim_period_reward(self.saved, 3), (rules.OK, [(3, 10)]))
        self.assertEqual(rules.claim_period_reward(self.saved, 3), (rules.NOT_READY, []))
        self.assertEqual(rules.claim_all_period_rewards(self.saved), (rules.OK, [(3, 20)]))

    # Tasks count stars of their area and are claimed once.
    def test_tasks(self):
        self.assertEqual(rules.claim_task(self.saved, 5), (rules.UNKNOWN, []))
        self.assertEqual(rules.claim_task(self.saved, 101), (rules.NOT_READY, []))
        rules.record_result(self.saved, 1, 5, [1, 2, 3])
        entry = rules.task_entry(self.saved, rules.TASKS[101])
        self.assertEqual((entry["state"], entry["progress"][0]["progress"]), (task_states.CLAIMABLE, 2))
        self.assertEqual(rules.claim_task(self.saved, 101), (rules.OK, [(2, 5)]))
        self.assertEqual([e["state"] for e in rules.task_entries(self.saved)], [task_states.CLAIMED, task_states.IN_PROGRESS])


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


# The messages, pushes and fight results.
class GateTest(unittest.TestCase):
    PVP = "gs2c_update_week_acty_pvp_data"    # the Core Area update

    # A new account and a connection whose services are recorded.
    def setUp(self):
        new_save()
        self.player, self.router = Player(), Router()
        record = lambda what: lambda *args, **kwargs: self.player.push(what, args)
        services = gate_module.MultiverseServices(
            stage_routes=rules.routes(), eval_star_condition=lambda condition, *rest: condition["id"] < 3,
            push_tower_progress=record("result"), push_achievement_progress=record("achievements"),
            count_core_stars=record("battle_pass"), push_task_list=record("tasks"), push_task=record("task"),
            grant_items=record("grant"),
            leaderboard=lambda name: {"rank_list": {"rank_list": [{"rank": 1, "value": 3, "snapinfo": {}}],
                                                    "my_rank": {"rank": 1, "value": 3, "snapinfo": {}}, "total_rank": 1}})
        self.mode = gate_module.InfiniteMultiverse(self.player, services)
        self.mode.register(self.router)

    # Sends one request and returns what was sent for it.
    def ask(self, name, body=None):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.sent()

    # The answer's error number.
    def error(self, name, body=None):
        self.ask(name, body)
        return self.player.events[-1][1]["errcode"]

    # Joining needs the unlock; changes that work resend the Core Area before answering.
    def test_messages(self):
        self.assertEqual(self.error("c2gs_in_participate_week_acty_pvp", {"segment": 2}), gate_module.REFUSED)
        self.assertEqual(self.error("c2gs_change_week_acty_pvp_segment", {"segment": 2}), gate_module.REFUSED)
        saved = rules.load("a")
        saved["fixed"]["2"] = {"stars": [1]}
        rules.save("a", saved)
        self.assertEqual(self.ask("c2gs_in_participate_week_acty_pvp", {"segment": 9}), [self.PVP, "reply"])
        self.assertEqual(rules.load("a")["pvp"]["segment"], 1)
        self.assertEqual(self.ask("c2gs_change_week_acty_pvp_segment", {"segment": 2}), [self.PVP, "reply"])
        self.assertEqual(self.ask("c2gs_set_week_acty_pvp_formation", {"stage": 11}), [self.PVP, "reply"])
        self.assertEqual(self.error("c2gs_set_week_acty_pvp_formation"), gate_module.REFUSED)
        self.assertEqual(self.ask("c2gs_week_acty_pvp_epi_reset", {"stage": 11}), [self.PVP, "reply"])
        self.assertEqual(self.error("c2gs_week_acty_pvp_epi_reset", {"stage": 1}), gate_module.REFUSED)
        for name in ("c2gs_week_acty_prepare_epi_stat_reward", "c2gs_pvp_task_get_reward"):
            self.assertEqual(self.error(name), gate_module.REFUSED, name)
        for name in ("c2gs_week_acty_pvp_read", "c2gs_click_segment_settlement_notify"):
            self.assertEqual(self.ask(name), ["reply"], name)
        self.ask("c2gs_get_week_acty_rank_data")
        self.assertEqual(self.player.events[-1][1]["rank_list"][0]["cup_num"], 3)

    # Weekly rewards are given before the Core Area update.
    def test_week_rewards(self):
        self.assertEqual(self.ask("c2gs_get_week_acty_pvp_periods_award", {"star": 3}), ["reply"])
        saved = rules.load("a")
        rules.ensure_period(saved)
        saved["pvp"]["periods_max_star"] = 3
        rules.save("a", saved)
        self.assertEqual(self.ask("c2gs_get_week_acty_pvp_periods_award", {}), ["grant", self.PVP, "reply"])

    # Before login every message is refused and nothing is sent.
    def test_before_login(self):
        self.player.account_id = ""
        for name in ("c2gs_tower_settlement_before", "c2gs_week_acty_pvp_read", "c2gs_get_week_acty_rank_data"):
            self.assertEqual(self.ask(name), ["reply"], name)
        self.player.events.clear()
        self.mode.push_all()
        self.mode.stage_finished(1, True)
        self.assertEqual((self.mode.task_entries(), self.player.events), ([], []))

    # A Peripheral win updates its rows; the breakdown can be asked for afterwards; a loss scores 0.
    def test_fixed_results(self):
        self.mode.stage_started(rules.routes()[1], 11)
        self.mode.stage_finished(1, True, elapsed_seconds=10)
        row = "gs2c_update_week_acty_prepare_war_epi"
        self.assertEqual(self.player.sent(), ["achievements", "result", row, row, "gs2c_week_acty_pvp_data", "tasks"])
        self.ask("c2gs_tower_settlement_before")
        self.assertGreater(self.player.events[-1][1]["week_acty_fraction"]["second_fraction"], 0)
        self.mode.stage_finished(1, False)
        self.ask("c2gs_tower_settlement_before")
        self.assertEqual(rules.total(self.player.events[-1][1]["week_acty_fraction"]), 0)
        self.player.events.clear()
        self.mode.stage_finished(999, True)
        self.assertEqual(self.player.events, [])

    # A Core Area win goes to the chosen stage, counts for the battle pass; failing sends are only logged.
    def test_core_results_and_failures(self):
        self.mode.stage_started(rules.routes()[21], 21)
        self.mode.stage_finished(21, True, elapsed_seconds=10)
        self.assertEqual(self.player.sent(), ["achievements", "result", self.PVP, "battle_pass", "tasks"])
        self.assertIn("21", rules.load("a")["pvp"]["stages"])
        self.player.events.clear()
        self.mode.stage_finished(21, True)
        self.assertNotIn("tasks", self.player.sent())
        with mock.patch.object(rules, "pvp_body", side_effect=RuntimeError("broken")):
            self.mode._services = self.mode._services._replace(push_tower_progress=mock.Mock(side_effect=RuntimeError("x")))
            self.mode.stage_finished(21, True)
            self.mode.push_all()
        self.assertTrue(any("failed" in text for kind, text in self.player.events if kind == "log"))

    # Task claims give the items, resend every task and then the claimed ones.
    def test_login_and_tasks(self):
        self.mode.push_all()
        self.assertEqual(self.player.sent(), ["gs2c_week_acty_prepare_war_epi_list", "gs2c_week_acty_pvp_data"])
        self.assertEqual(len(self.mode.task_entries()), 2)
        self.player.events.clear()
        self.mode.claim_tasks([101])
        self.assertEqual(self.player.sent(), [])
        saved = rules.load("a")
        saved["fixed"]["1"] = {"stars": [1, 2]}
        rules.save("a", saved)
        self.mode.claim_tasks([101, 201])
        self.assertEqual(self.player.sent(), ["grant", "tasks", "task"])
        self.player.events.clear()
        self.mode._push_fixed_row(999)
        self.assertEqual(self.player.events, [])


if __name__ == "__main__":
    unittest.main()
