# Tests of support characters (features/assist), saved squads (features/squads) and client data (features/client_data).

import unittest
from unittest import mock

import support
from core.router import Request, Router

NOW = [100 * 86400]    # the stand-in clock
# A made-up support character table. Characters 7 and 8 are element 2, character 9 element 3.
TABLE = {
    "elements": [2, 3], "buddy_element": {"7": 2, "8": 2, "9": 3}, "push_number": 3, "friend_number": 2,
    "stranger_help_cnt": 2, "friend_help_award": 20, "stranger_help_award": 15, "friend_point_limit": 30,
    "assist_points": [500],
    "correction": [{"min_level": 10, "buddy_level": 60, "buddy_break": 4, "equip_level": 60, "equip_break": 4},
                   {"min_level": 1, "buddy_level": 20, "buddy_break": 2, "equip_level": 15, "equip_break": 1}],
    "skill_need_break": {"70": [0, 2, 3]},
}


# Stands in for state_store: progress, weapons, skills, settings blocks and the support counters.
class Store(support.ProfileStore):
    # An account "me" with friends "ann" and "bob"; "eve" is not a friend.
    def reset(self):
        self.profiles = {
            "me": {"friend_list": {"101": 1, "102": 1}},
            "ann": {"buddy_progress": {"7": {}, "8": {}}, "assist_buddy_list": [7, 0, 8, 9]},
            "bob": {"buddy_progress": {"7": {}, "9": {}}, "assist_buddy_list": [7, 9, 6]},
            "eve": {"buddy_progress": {"9": {}}, "assist_buddy_list": [9]},
        }
        self.instance = {"weapon_id": 2000, "lv": 50, "break_lv": 3, "advance": 2}
        self.uses, self.points, self.netdisk = {}, [], {}
        self.finished = []    # the story nodes the account finished

    # The finished story nodes.
    def get_finished_node_ids(self, account):
        return list(self.finished)

    # A character maxed beyond what a new borrower may use.
    def get_buddy_progress(self, account, character):
        return {"lv": 50, "break_lv": 3, "advance": 2, "talent_lv": 0}

    # The equipped weapon's id.
    def get_equipped_instance_id(self, account, character):
        return 1 if self.instance else None

    # The equipped weapon.
    def get_instance(self, account, instance):
        return self.instance

    # A skill at its top level.
    def get_skill_progress(self, account, character, skill):
        return {"lv": 3}

    # Uses counted on one day.
    def assist_uses_today(self, account, day, key="assist_uses"):
        return self.uses.get((account, day, key), 0)

    # Counts one use.
    def assist_uses_add(self, account, day, key="assist_uses"):
        self.uses[(account, day, key)] = self.assist_uses_today(account, day, key) + 1
        return self.uses[(account, day, key)]

    # Records points earned.
    def assist_points_credit(self, account, day, amount, limit):
        self.points.append((account, amount, limit))
        return amount

    # Points due and paid for yesterday.
    def assist_points_settle(self, account, day):
        return self.points.pop() if self.points and self.points[-1][0] == "due" else (0, 0)

    # Saves one settings block.
    def save_netdisk(self, account, block, text):
        self.netdisk[block] = text

    # The saved settings blocks.
    def load_netdisk(self, account):
        return [{"type": block, "pack_string": text} for block, text in self.netdisk.items()]


STORE = Store()    # the saved accounts
STORE.reset()
UUIDS = {"me": 100, "ann": 101, "bob": 102, "eve": 103}    # each account's uuid
ONLINE = {}    # account -> its stand-in connection while online
DIRECTORY = support.stub(    # stands in for the account directory
    "core.directory", DEFAULT_AVATAR=700, uuid_of=UUIDS.get, all_accounts=lambda: list(UUIDS),
    account_by_uuid=lambda uuid: next((name for name, found in UUIDS.items() if found == uuid), None),
    display_name=lambda account, profile: account.title(), online_gate=ONLINE.get)
POWER = mock.Mock(return_value=900)    # stands in for the combat power formula
ACHIEVEMENTS = support.stub("features.achievements.rules", bump=mock.Mock())    # counts borrows
RIG = support.stub("test_rig", assist_counter_probe=mock.Mock(return_value=None))    # the developer's counter override
SWITCHES = []    # what the potential switches read as, one value per read
STUBS = {    # what the real modules are replaced with
    "gamedata": support.stub("gamedata", DATA_DIR="data", read_json=lambda path: TABLE), "state_store": STORE,
    "clock": support.stub("clock", time=lambda: NOW[0]), "features.roster.combat_power": support.stub("combat_power", calc_buddy_final_score=POWER),
    "features.seer_level.seer": support.stub("seer", level_in_profile=lambda profile: 30), "core.directory": DIRECTORY,
    "core.daily_reset": support.stub("core.daily_reset", day_index=lambda now: now // 86400),
    "features.achievements.rules": ACHIEVEMENTS,
    "features.player_card.rules": support.stub("features.player_card.rules", ASSIST_SLOT_COUNT=3),
    "test_rig": RIG,
    "features.roster.potential_toggle": support.stub("potential_toggle", SAVE_TYPE=4, limits=lambda account: SWITCHES.pop(0))}
# Modules rebuilt around the stand-ins, and forgotten again so other tests do not find them.
MODULES = ["core.directory", "core.daily_reset", "features.achievements.rules", "features.player_card.rules",
           "features.assist.data", "features.assist.limits", "features.assist.rules", "features.assist.gate",
           "features.squads.rules", "features.squads.gate", "features.client_data.gate"]
support.forget(*MODULES)
assist_gate = support.import_with("features.assist.gate", STUBS)    # imports the support rules, limits and table
squads_gate = support.import_with("features.squads.gate", STUBS)    # saved squads
client_gate = support.import_with("features.client_data.gate", STUBS)    # client data
rules, data, limits = assist_gate.rules, assist_gate.data, assist_gate.rules.limits    # the ones the gate uses
support.forget(*MODULES)

CATALOG = {character: {"skills": [70, 71]} for character in (7, 8, 9)}    # every character has two skills


# Builds a row's lookups; `built` is what the owner's own game shows for a character.
def lookups(built=None):
    shown = {"power": 5000, "fashion": 33, "puzzle_graph": {"puzzle_place_infos": [1]}} if built is None else built
    return rules.RowLookups(build_character=lambda owner, character: shown, catalog=CATALOG, skill_max={70: 4},
                            advance_bonus=lambda advance: 3, seer_level=lambda: 1, log=mock.Mock())


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "me"    # the borrower

    # Starts with nothing recorded.
    def __init__(self):
        self.events = []    # what happened, as (kind, detail), kept in order because order matters
        self.support, self.achievements = mock.Mock(), mock.Mock()    # what a friend's connection is asked to do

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


# Borrower limits.
class LimitsTest(unittest.TestCase):
    # A new account set.
    def setUp(self):
        STORE.reset()

    # The highest reached band applies; talent follows the lowered breakthrough; skills stop at what it allows.
    def test_limits(self):
        self.assertEqual([limits.band(level)["min_level"] for level in (None, 9, 10, 99)], [1, 1, 10, 10])
        self.assertEqual([limits.talent_for_break(level) for level in (0, 1, 3, 20)], [0, 0, 2, 5])
        self.assertEqual([limits.skill_level_cap(70, level) for level in (1, 2, 3)], [1, 2, 3])
        self.assertEqual(limits.skill_level_cap(99, 3), 1)
        self.assertEqual(limits.capped(1, 50, 3, 50, 3, 5),
                         {"lv": 20, "break_lv": 2, "weapon_lv": 15, "weapon_break_lv": 1, "talent_lv": 1})
        built = limits.owner_build("ann", 7, 10)
        self.assertEqual((built["lv"], built["break_lv"], built["talent_lv"], built["advance"]), (50, 3, 2, 2))
        self.assertEqual(built["equip"], {"id": 2000, "lv": 50, "break_lv": 3, "advance": 2})
        STORE.instance = None
        self.assertIsNone(limits.owner_build("ann", 7, 1)["equip"])


# The support rules.
class RulesTest(unittest.TestCase):
    # A new account set.
    def setUp(self):
        STORE.reset()
        NOW[0] = 100 * 86400
        POWER.side_effect = None

    # A row shows the owner's character after the borrower's limits.
    def test_row(self):
        row = rules.support_row(lookups(), "ann", 7, data.FRIEND_ROW, 4)
        self.assertEqual((row["uuid"], row["lv"], row["break_lv"], row["weapon_lv"], row["power"], row["index"]),
                         (101, 20, 2, 15, 900, 4))
        self.assertEqual(row["skill"], [{"id": 70, "lv": 4, "virtual_level": 2}, {"id": 71, "lv": 1, "virtual_level": 1}])
        self.assertEqual(row["snap_info"], {"uuid": 101, "name": "Ann", "face_id": 700, "grade": 30})
        self.assertIsNone(rules.support_row(lookups(built={}), "ann", 7, 1, 1))
        STORE.instance, POWER.side_effect = None, ValueError("no formula")
        row = rules.support_row(lookups(), "ann", 7, 1, 1)
        self.assertEqual((row["weapon_id"], row["weapon_lv"], row["power"]), (0, 1, 5000))
        shown = {"power": 1, "fashion": 0, "puzzle_graph": None}
        POWER.side_effect = None
        self.assertEqual(rules.support_row(lookups(built=shown), "ann", 7, 1, 1)["puzzle_graph"], None)

    # Only friends' owned, listed characters of a shown element are offered, up to the friend limit per element.
    def test_pool(self):
        offered = rules.pool(lookups(), "me", 0)
        self.assertEqual(sorted(offered), [2, 3])
        self.assertEqual((len(offered[2]), len(offered[3])), (2, 1))
        self.assertEqual(offered[3][0]["uuid"], 102)
        self.assertEqual(sorted(row["index"] for rows in offered.values() for row in rows), [1, 2, 3])
        self.assertEqual(rules.pool(lookups(built={}), "me", 0), {2: [], 3: []})
        self.assertEqual(rules.pool(lookups(), "", 0), {2: [], 3: []})

    # A pick needs an offered row, a stage that allows it, a team position and borrows left today.
    def test_pick(self):
        row = rules.pool(lookups(), "me", 0)[3][0]
        wanted = {"episode_id": 500, "pos": 2, "element_id": 3, "index": row["index"]}
        saved, found, owner = rules.pick(lookups(), "me", 0, wanted)
        self.assertEqual((saved, found["id"], owner), (True, 9, "bob"))
        self.assertEqual(STORE.profiles["me"]["assist_pick"], {"point_id": 500, "pos": 2, "owner": "bob", "buddy_id": 9})
        for change in ({"episode_id": 1}, {"pos": 0}, {"index": 99}, {"element_id": None}):
            self.assertFalse(rules.pick(lookups(), "me", 0, {**wanted, **change})[0], change)
        STORE.uses[("me", 100, "assist_uses")] = 2
        self.assertEqual(rules.pick(lookups(), "me", 0, wanted)[0], False)

    # A borrow counts only when the picked character is in the team as a borrowed member.
    def test_count_borrow(self):
        borrowed = {"buddys": [{"buddy_type": 3, "buddy_id": 9}]}
        self.assertIsNone(rules.count_borrow("me", borrowed))
        STORE.update_profile("me", assist_pick={"owner": "bob", "buddy_id": 9})
        for account, team in (("", borrowed), ("me", None), ("me", {"buddys": [{"buddy_type": 1, "buddy_id": 9}]}),
                              ("me", {"buddys": [{"buddy_type": 3, "buddy_id": 7}]})):
            self.assertIsNone(rules.count_borrow(account, team))
        borrow = rules.count_borrow("me", borrowed)
        self.assertEqual((borrow.owner, borrow.character, borrow.uses, borrow.lent, borrow.points), ("bob", 9, 1, 1, 20))
        ACHIEVEMENTS.bump.assert_called_with("bob", "assist_borrowed")
        STORE.profiles["me"]["friend_list"] = {}
        self.assertEqual(rules.count_borrow("me", borrowed).points, 15)


# The support messages.
class SupportMessagesTest(unittest.TestCase):
    # A new account set and a connection with support characters.
    def setUp(self):
        STORE.reset()
        ONLINE.clear()
        RIG.assist_counter_probe.return_value = None
        self.player, self.router, self.grant = Player(), Router(), mock.Mock()
        self.support = assist_gate.SupportCharacters(self.player, assist_gate.AssistServices(lookups(), self.grant))
        self.support.register(self.router)

    # Sends one request and returns what was sent for it.
    def ask(self, name, body=None):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.sent()

    # Refreshing answers first, then sends the screen with the time of the refresh.
    def test_refresh(self):
        for name in ("c2gs_refresh_push_list", "c2gs_refresh_all_push_list"):
            self.assertEqual(self.ask(name), ["reply", "gs2c_assist_fight_data"])
        self.assertEqual(self.player.first("gs2c_assist_fight_data")["refresh_time"], NOW[0])

    # Points that fell due are paid before the screen is sent; the developer's override replaces counters only.
    def test_screen(self):
        STORE.points = [("due", 0)]
        with mock.patch.object(STORE, "assist_points_settle", return_value=(40, 40)):
            self.support.push_pool()
        self.grant.assert_called_with([(data.MUTUAL_AID_ITEM, 40)], popup=False)
        self.assertEqual(self.player.first("gs2c_assist_fight_data")["yesterday_friend_point"], 40)
        RIG.assist_counter_probe.return_value = {"today_assist_cnt": "7", "refresh_time": 1}
        self.player.events.clear()
        self.support.push_pool()
        body = self.player.first("gs2c_assist_fight_data")
        self.assertEqual((body["today_assist_cnt"], body["refresh_time"]), (7, NOW[0]))
        self.assertEqual([group["element_id"] for group in body["buddy_data"]], [2, 3])
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        self.player.events.clear()
        self.support.push_pool()
        self.assertIn("failed", self.player.events[-1][1])
        self.player.account_id = ""
        self.player.events.clear()
        self.support.push_pool()
        self.assertEqual(self.player.events, [])

    # Picks answer 0 or the refusal number; a failure is a refusal.
    def test_pick(self):
        row = rules.pool(lookups(), "me", 0)[3][0]
        wanted = {"episode_id": 500, "pos": 2, "element_id": 3, "index": row["index"]}
        self.ask("c2gs_set_fight_assist_buddy", wanted)
        self.assertEqual(self.player.first("reply"), {"errcode": 0})
        for body in (None, {"episode_id": "x"}):
            self.ask("c2gs_set_fight_assist_buddy", body)
            self.assertEqual(self.player.first("reply"), {"errcode": assist_gate.REFUSED})
        self.assertEqual(self.support.row("ann", 7, 1, 0)["index"], 0)

    # A counted borrow updates the borrower's screen, and the owner's if online.
    def test_borrow(self):
        STORE.update_profile("me", assist_pick={"owner": "bob", "buddy_id": 9})
        team = {"buddys": [{"buddy_type": 3, "buddy_id": 9}]}
        self.support.count_borrow({})
        self.assertEqual(self.player.sent(), [])
        self.support.count_borrow(team)
        self.assertEqual(self.player.sent(), ["gs2c_assist_fight_data"])
        ONLINE["bob"] = owner = Player()
        self.support.count_borrow(team)
        owner.support.push_pool.assert_called_once_with()
        owner.achievements.push_progress.assert_called_once_with(data.LENT_ACHIEVEMENTS)


# Saved squads and client data.
class SquadsAndClientDataTest(unittest.TestCase):
    # A new account and a connection with both features.
    def setUp(self):
        STORE.reset()
        self.player, self.router = Player(), Router()
        self.use, self.push_character = mock.Mock(), mock.Mock()
        self.squads = squads_gate.Squads(self.player, self.use)
        self.squads.register(self.router)
        self.client = client_gate.ClientData(self.player, self.push_character)
        self.client.register(self.router)

    # Sends one request and checks it is answered "success".
    def ask(self, name, body):
        self.player.events.clear()
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        self.assertEqual(self.player.first("reply"), {"errcode": 0})

    # Formations keep their names; squads without an id are ignored.
    def test_formations(self):
        self.ask("c2gs_prefab_team_save", {"prefab_team": {"id": 1, "name": "first"}})
        self.ask("c2gs_prefab_team_save", {"prefab_team": {"name": "no id"}})
        self.ask("c2gs_prefab_team_save", {})
        self.assertEqual(STORE.profiles["me"]["prefab_teams"],
                         {"1": {"id": 1, "name": "first", "buddys": [], "main_pos": 1}})
        self.squads.push_formations()
        self.assertEqual(len(self.player.first("g2sc_prefab_team_list")["prefab_team_list"]), 1)

    # A mode team with members is fought with and remembered; an empty one is only saved.
    def test_mode_teams(self):
        team = {"id": 3, "buddys": [{"buddy_id": 7}], "main_pos": 2}
        self.ask("c2gs_fight_team_save", {"fight_team": team})
        self.use.assert_called_once_with(team)
        self.assertEqual(STORE.profiles["me"]["last_fight_team"], team)
        self.ask("c2gs_fight_team_save", {"fight_team": {"id": 4}})
        self.ask("c2gs_fight_team_save", {})
        self.assertEqual(self.use.call_count, 1)
        self.assertEqual(sorted(STORE.profiles["me"]["fight_teams"]), ["3", "4"])
        self.squads.push_mode_teams()
        listed = self.player.first("g2sc_fight_team_list")["fight_team_list"]
        self.assertEqual([entry["name"] for entry in listed], ["", ""])

    # Saved potential switches re-send only the characters they change; other blocks are just kept.
    def test_settings(self):
        SWITCHES[:] = [{7: 1, 8: 2}, {7: 1, 9: 3}]
        self.ask("c2gs_netdisk_save_data", {"type": 4, "pack_string": "packed"})
        self.assertEqual(self.push_character.call_args_list, [mock.call(8), mock.call(9)])
        self.ask("c2gs_netdisk_save_data", {"type": 1, "pack_string": "plain"})
        self.ask("c2gs_netdisk_save_data", {"type": 1})
        self.assertEqual(STORE.netdisk, {4: "packed", 1: "plain"})
        self.ask("c2gs_pop_widget_up", {"widget_id": 1})
        self.player.events.clear()
        self.client.push_settings()
        self.client.push_login_windows()
        self.assertEqual(self.player.sent(), ["gs2c_netdisk_data", "gs2c_pop_widget_list"])
        self.assertEqual(self.player.first("gs2c_pop_widget_list"), {"widget_id_list": [1, 11]})

    # A window waits for its story node: the sign-in calendar and the first purchase offer no longer open in the middle
    # of a new account's tutorial. A window without a node condition is always sent.
    def test_login_windows_wait_for_their_node(self):
        with mock.patch.dict(client_gate.WINDOW_NODES, {1: 7, 11: 7, 12: 26}, clear=True):
            self.client.push_login_windows()
            self.assertEqual(self.player.first("gs2c_pop_widget_list"), {"widget_id_list": []})
            STORE.finished = [7]
            self.player.events.clear()
            self.client.push_login_windows()
            self.assertEqual(self.player.first("gs2c_pop_widget_list"), {"widget_id_list": [1, 11]})
            self.assertEqual(client_gate.due_windows((1, 5, 12), {7}), [1, 5])

    # The login lists log instead of raising.
    def test_push_errors(self):
        self.player.push = mock.Mock(side_effect=RuntimeError("gone"))
        for push in (self.squads.push_formations, self.squads.push_mode_teams, self.client.push_settings,
                     self.client.push_login_windows):
            self.player.events.clear()
            push()
            self.assertIn("failed", self.player.events[-1][1])


if __name__ == "__main__":
    unittest.main()
