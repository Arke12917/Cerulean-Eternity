# Tests of the leaderboards (features/leaderboards), with made-up accounts and results.

import types
import unittest

import support
from core.router import Request, Router

STORE = support.ProfileStore()    # the saved accounts
ACCOUNTS = ["ann", "bob", "cat"]    # every account on this stand-in server, in id order
# Stands in for the account directory: ids follow ACCOUNTS.
DIRECTORY = support.stub("directory", DEFAULT_AVATAR=7, all_accounts=lambda: list(ACCOUNTS),
                         uuid_of=lambda name: ACCOUNTS.index(name) + 1,
                         display_name=lambda name, profile=None: name.title())
# Core Area with 2 rotations: a profile's "area" entry is its board entry.
WEEKLY = support.stub("features.multiverse.rules", RANK_NAME="core_board", CYCLES=2,
                      board_entry=lambda profile, rotation: profile.get("area", {}).get(rotation, {"stars": 0}))
# Stands in for the profile card builder: every character is shown with the same power and outfit.
CARDS = support.stub("cards", character_snapshot=lambda profile, character, account: {"power": 70, "fashion": 9})
# Positions carry the potential level as the real module packs it, here simply added times 100.
TOGGLE = support.stub("potential_toggle", pack_pos=lambda pos, count: pos if count is None else pos + 100 * (count + 1))
# Stands in for the Seer level reader: the saved level, 1 when none is saved, as the real one does.
SEER = support.stub("seer", level_in_profile=lambda profile: int((profile.get("seer") or {}).get("lv") or 1))
STUBS = {"state_store": STORE, "features.multiverse.rules": WEEKLY, "features.roster.potential_toggle": TOGGLE,
         "features.seer_level.seer": SEER}    # what the real modules are replaced with
support.forget("features.multiverse.rules", "features.leaderboards.rules", "features.leaderboards.gate")    # so the stand-in above is imported
board_gate = support.import_with("features.leaderboards.gate", STUBS)    # tested together with the rules
rules = board_gate.rules    # the rules the gate uses
rules.directory, rules.cards = DIRECTORY, CARDS    # the stand-ins, for this module only
BOSS_POINTS = {410001: {"base_id": 1}}    # one boss stage, of boss 1
NOW = 1_800_000_000 // 300 * 300    # a moment at the start of a refresh period (5 minutes)


# The boards.
class BoardsTest(unittest.TestCase):
    # Three accounts with results on every board.
    def setUp(self):
        rules.BOARDS.clear()
        STORE.profiles.clear()
        STORE.profiles.update({
            "ann": {"boss_fight_pass_times": {"1": 30}, "infinite_scores": {"1": {"score": 500}}, "seer": {"lv": 12},
                    "minesweeper": {"tiers": {"2": {"history": 10, "best_floor": 4}}}},
            "bob": {"boss_fight_pass_times": {"1": 20}, "boss_fight_squads": {"1": [{"buddy_id": 5, "pot": 1}]},
                    "infinite_scores": {"1": {"score": 900, "fight_time": 80, "coeff": 1.5, "buddys": [{"pos": 2, "buddy_id": 5}]}},
                    "area": {1: {"stars": 3, "boss_time": None, "squad": []}}},
            "cat": {"boss_fight_pass_times": {"1": -1}, "infinite_scores": {"1": {"score": 900, "fight_time": 70}},
                    "area": {1: {"stars": 3, "boss_time": 55, "squad": [{"buddy_id": 5, "pot": 0}]}}, "face_id": 8},
        })

    # A board's answer for ann, at the moment `now` (the start of a refresh period unless given).
    def board(self, name, me="ann", now=NOW):
        return rules.board_answer(name, me, 1, BOSS_POINTS, lambda: [{"pos": 1, "buddy_id": 6, "power": 3}], now)["rank_list"]

    # A board is built once per refresh period, whoever asks and however often: a new result shows at the next period.
    # (Every request used to load every account and rank them again.)
    def test_boards_are_rebuilt_once_per_period(self):
        first = self.board("boss_fight-410001")
        STORE.profiles["ann"]["boss_fight_pass_times"]["1"] = 5    # ann beats her time, and now would be first
        self.assertEqual(self.board("boss_fight-410001", now=NOW + 299)["rank_list"][0]["snapinfo"]["name"], "Bob")
        self.assertIs(self.board("boss_fight-410001", me="bob", now=NOW + 299)["rank_list"], first["rank_list"])
        later = self.board("boss_fight-410001", now=NOW + 300)
        self.assertEqual([e["snapinfo"]["name"] for e in later["rank_list"]], ["Ann", "Bob"])
        self.assertEqual((first["refresh_time"], later["refresh_time"]), (NOW + 300, NOW + 600))

    # Each viewer gets their own row from the shared board, and an unknown board is not kept.
    def test_viewers_share_a_board(self):
        self.assertEqual(self.board("boss_fight-410001", me="ann")["my_rank"]["rank"], 2)
        self.assertEqual(self.board("boss_fight-410001", me="bob")["my_rank"]["rank"], 1)
        self.assertEqual(self.board("boss_fight-410001", me="cat")["my_rank"]["rank"], rules.UNRANKED)
        self.board("boss_fight-9")
        self.assertEqual(list(rules.BOARDS._boards), ["boss_fight-410001"])

    # Fastest first, the saved squad shown, negative times left out.
    def test_boss(self):
        answer = self.board("boss_fight-410001")
        self.assertEqual([(e["snapinfo"]["name"], e["value"]) for e in answer["rank_list"]], [("Bob", 20), ("Ann", 30)])
        self.assertEqual(answer["rank_list"][0]["infinite_data"]["buddy_list"],
                         [{"pos": 201, "buddy_id": 5, "power": 0, "fashion": 0}])
        self.assertEqual((answer["my_rank"]["rank"], answer["total_rank"]), (2, 2))

    # Every row shows the player's own Seer level (1 for one who never gained experience); it showed 60 for everyone.
    def test_rows_show_the_seer_level(self):
        answer = self.board("boss_fight-410001")
        self.assertEqual({e["snapinfo"]["name"]: e["snapinfo"]["grade"] for e in answer["rank_list"]}, {"Bob": 1, "Ann": 12})
        unranked = self.board("core_board-1")["my_rank"]
        self.assertEqual(unranked["snapinfo"]["grade"], 12)

    # With equal stars, a finished boss time beats none.
    def test_core_area(self):
        answer = self.board("core_board-1")
        self.assertEqual([e["snapinfo"]["name"] for e in answer["rank_list"]], ["Cat", "Bob"])
        self.assertEqual(answer["rank_list"][0]["infinite_data"]["buddy_list"], [{"pos": 101, "buddy_id": 5, "power": 70, "fashion": 9}])
        self.assertEqual((answer["my_rank"]["rank"], answer["my_rank"]["snapinfo"]["name"]), (rules.UNRANKED, "Ann"))

    # Minesweeper rows carry the best floor; Brute Force ties break by time and the viewer's missing squad is the live one.
    def test_minesweeper_and_brute_force(self):
        self.assertEqual(self.board("minesweeper-2")["rank_list"][0]["floor_idx"], 4)
        answer = self.board("new_infinite_score-1")
        self.assertEqual([e["snapinfo"]["name"] for e in answer["rank_list"]], ["Cat", "Bob", "Ann"])
        self.assertEqual(answer["rank_list"][2]["infinite_data"]["buddy_list"], [{"pos": 1, "buddy_id": 6, "power": 3, "fashion": 0}])
        # Only the viewer's own row gets the live squad: bob sees ann's row without it, from the same shared board.
        self.assertEqual(self.board("new_infinite_score-1", me="bob")["rank_list"][2]["infinite_data"]["buddy_list"], [])
        self.assertEqual(answer["rank_list"][0]["infinite_data"]["buddy_list"], [])
        self.assertEqual(answer["rank_list"][0]["floor_idx"], rules.BRUTE_FORCE_FLOOR)

    # Unknown boards, bosses, rotations and numbers answer empty; before login the viewer has no name.
    def test_unknown(self):
        for name in ("boss_fight-9", "core_board-0", "core_board-3", "other-1", "boss_fight-x", "", "nodash"):
            self.assertEqual(self.board(name)["rank_list"], [], name)
        self.assertEqual(self.board("minesweeper-1", me="")["my_rank"]["snapinfo"]["name"], rules.NAMELESS)


# The message.
class MessageTest(unittest.TestCase):
    # The answer is sent as the reply, also for a message without a board name.
    def test_reply(self):
        rules.BOARDS.clear()
        STORE.profiles.clear()
        replies = []
        player = types.SimpleNamespace(account_id="ann", log=lambda text: None,
                                       reply=lambda request, body: replies.append(body))
        boards = board_gate.Leaderboards(player, board_gate.LeaderboardServices(lambda: 0, BOSS_POINTS, list))
        router = Router()
        boards.register(router)
        for body in ({"rank_name": "minesweeper-1"}, None):
            self.assertTrue(router.dispatch(Request("c2gs_get_rank_list", 1, 1, body)))
        self.assertEqual([reply["rank_list"]["rank_name"] for reply in replies], ["minesweeper-1", ""])


if __name__ == "__main__":
    unittest.main()
