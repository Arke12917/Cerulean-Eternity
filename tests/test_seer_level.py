# Tests of the Seer level (features/seer_level), with a stand-in level table.

import unittest
from unittest import mock

import support


# Stands in for features/seer_level/seer.py: levels 2 and 3 each reach a journey, and level 3 opens screen 40.
class Seer:
    EXP_ITEM, JOURNEY_COMPLETE, JOURNEY_GAINED = 1, 1, 2    # the item and journey states

    # Level 1 with no experience and no claims.
    def __init__(self):
        self.saved, self.claimed = {"lv": 1, "exp": 0}, set()    # the level record and claimed journeys

    # The saved level.
    def load(self, account):
        return dict(self.saved)

    # Journeys 1 and 2, with their states.
    def journey_levels(self, account):
        return [{"level": journey, "state": 2 if journey in self.claimed else int(self.saved["lv"] > journey)}
                for journey in (1, 2)]

    # The journeys reached between two levels.
    def journeys_reached(self, old, new):
        return [journey for journey in (1, 2) if old < journey + 1 <= new]

    # The screens opened between two levels.
    def newly_open_systems(self, old, new):
        return [40] if old < 3 <= new else []

    # Screen 59 waits for stage 300020 and screen 2003 for stage 7.
    SYS_NODES = {59: 300020, 2003: 7}

    # The screens that finishing a stage opens.
    def systems_opened_by_node(self, node):
        return sorted(system for system, opening in self.SYS_NODES.items() if opening == node)

    # Claims a reached journey once.
    def journey_claim(self, account, journey):
        if journey not in (1, 2) or journey in self.claimed or self.saved["lv"] <= journey:
            return 1, []
        self.claimed.add(journey)
        return 0, [(2, 100)]


SEER = Seer()    # the saved level
DIRECTORY = support.stub("core.directory", display_name=lambda account: "Greg")    # names
FINISHED = support.stub("state_store", get_finished_node_ids=lambda account: [7])    # stage 7 is finished
STUBS = {"features.seer_level.seer": SEER, "core.directory": DIRECTORY,    # what the real modules are replaced with
         "clock": support.stub("clock", time=lambda: 1000), "state_store": FINISHED}
MODULES = ["features.seer_level.rules", "features.seer_level.gate"]    # rebuilt around the stand-ins
support.forget("core.directory", *MODULES)
seer_gate = support.import_with("features.seer_level.gate", STUBS)    # imports the rules
support.forget("core.directory", *MODULES)


# The connection side.
class SeerLevelTest(unittest.TestCase):
    # A new level 1 player.
    def setUp(self):
        SEER.__init__()
        self.player = support.RecordingPlayer()
        self.given = []    # rewards given
        self.level = seer_gate.SeerLevel(self.player, lambda items, source_system_id: self.given.append(items))

    # The role info names the player and the level; without an account it is a level 1 "Wanderer".
    def test_role_info(self):
        info = self.level.role_info()
        self.assertEqual((info["name"], info["lv"], info["last_login_time"], info["create_time"]),
                         ("Greg", 1, 1000, 1000))
        self.assertEqual((self.level.level(), info["time_scheme"]), (1, "Abroad"))
        self.player.account_id = ""
        self.assertEqual((self.level.role_info()["name"], self.level.level()), ("Wanderer", 1))

    # Nothing is synced before the game was told the level, or when nothing changed.
    def test_sync_waits(self):
        SEER.saved = {"lv": 2, "exp": 0}
        self.level.sync()
        self.level.role_info()
        self.level.sync()
        self.player.account_id = ""
        self.level.sync()
        self.assertEqual(self.player.sent(), [])

    # More experience re-sends the role info; a level-up also sends journeys and opened screens.
    def test_sync(self):
        self.level.role_info()
        SEER.saved = {"lv": 1, "exp": 5}
        self.level.sync()
        self.assertEqual(self.player.sent(), ["gs2c_role_base_info"])
        self.player.events.clear()
        SEER.saved = {"lv": 3, "exp": 0}
        self.level.sync()
        self.assertEqual(self.player.sent(), ["gs2c_player_upgrade", "gs2c_journey_update", "gs2c_journey_update",
                                              "gs2c_new_sysopen", "gs2c_role_base_info"])

    # A journey is claimed once; refusals are answered too.
    def test_claim(self):
        SEER.saved = {"lv": 2, "exp": 0}
        for body, expected in (({"level": 1}, 0), ({"level": 1}, 1), ({"level": 2}, 1), (None, 1)):
            self.player.events.clear()
            self.level._on_journey_reward(mock.Mock(body=body))
            self.assertEqual(self.player.first("reply"), {"errcode": expected})
        self.assertEqual(self.given, [[(2, 100)]])
        self.player.account_id = ""
        self.player.events.clear()
        self.level._on_journey_reward(mock.Mock(body={"level": 1}))
        self.assertEqual(self.player.first("reply"), {"errcode": 1})

    # The journey list; nothing without an account.
    def test_journeys(self):
        self.level.push_journeys()
        self.assertEqual(len(self.player.first("gs2c_journey_list")["levels"]), 2)
        self.player.account_id = ""
        self.player.events.clear()
        self.level.push_journeys()
        self.assertEqual(self.player.events, [])

    # Screens log errors instead of raising.
    def test_errors(self):
        self.level.role_info()
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        SEER.saved = {"lv": 3, "exp": 0}
        for push, args in ((self.level.sync, ()), (self.level.push_role_info, ()), (self.level.push_journeys, ()),
                           (self.level.push_journey, (1,))):
            self.player.events.clear()
            push(*args)
            self.assertIn("failed", self.player.lines()[-1])

    # Systems not locked by level or by a story stage are open, plus those their finished story stage opens; errors are logged.
    # The Babel Tower (59) stays closed until its stage 300020 is finished.
    def test_open_systems(self):
        SEER.open_systems = lambda level: [2, 3]
        self.level.push_open_systems()
        opened = self.player.first("gs2c_sysopen_list")["sysopen_list"]
        self.assertEqual((opened[:3], len(opened), opened[-1], 59 in opened), ([1, 4, 5], 78, 2003, False))
        everything = seer_gate.rules.open_systems(set(), [7, 300020], SEER.SYS_NODES)
        self.assertEqual((59 in everything, everything[-1]), (True, 2003))
        self.assertEqual(seer_gate.rules.open_systems(set(), [], SEER.SYS_NODES)[-1], 80)    # no stage finished: neither opens
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.level.push_open_systems()
        self.assertIn("failed", self.player.lines()[-1])

    # Finishing a stage that opens a screen sends the list again and tells the game the screen is new, without a re-login;
    # a stage that opens nothing, or no account, sends nothing. The new screen is in the list sent with it.
    def test_open_after_node(self):
        SEER.open_systems = lambda level: []
        FINISHED.get_finished_node_ids = lambda account: [7, 300020]
        self.level.open_after_node(300020)
        self.assertEqual(self.player.sent(), ["gs2c_sysopen_list", "gs2c_new_sysopen"])
        self.assertIn(59, self.player.first("gs2c_sysopen_list")["sysopen_list"])
        self.assertEqual(self.player.first("gs2c_new_sysopen"), {"sys_id": 59})
        self.player.events.clear()
        self.level.open_after_node(5)
        self.player.account_id = ""
        self.level.open_after_node(300020)
        self.assertEqual(self.player.sent(), [])
        FINISHED.get_finished_node_ids = lambda account: [7]

    # The journey message is the Seer level's.
    def test_register(self):
        router = mock.Mock()
        self.level.register(router)
        self.assertEqual(router.add.call_args.args[0], "c2gs_journey_gain_reward")


if __name__ == "__main__":
    unittest.main()
