# Tests of Friends (features/friends) and the account directory (core/directory), with made-up accounts.

import os
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import support
from core.router import Request, Router

NOW = [1_000_000]    # the stand-in clock's time, which tests move forward


# Stands in for state_store: profiles, the lock its "views" use, and character questions.
class Store(support.ProfileStore):
    # Starts empty.
    def __init__(self):
        super().__init__()
        self._lock = threading.RLock()    # the real store's lock, which friend changes hold
        self.weapons = {}                 # account -> {weapon id in the account: weapon}

    # The live view of all profiles, as the real store gives it.
    def _load_profiles(self):
        return self.profiles

    # Saving needs nothing here: the view is the storage.
    def _save_profiles(self, data):
        pass

    # Whether the account has the character.
    def is_buddy_owned(self, account, character):
        return str(character) in self.load_profile(account).get("buddy_progress", {})

    # The account's weapons.
    def list_instances(self, account):
        return self.weapons.get(account, {})

    # One weapon of the account.
    def get_instance(self, account, uuid):
        return self.weapons.get(account, {}).get(uuid)


STORE = Store()    # the saved accounts


# Stands in for the account index: account "pN" has player id N.
class Index:
    loaded = {}      # no account counts as loaded, unless a test adds one
    volatile = {}    # score summaries, set by the rank test

    # The player id of an account, or None.
    def uuid_of(self, name):
        return int(name[1:]) if name in STORE.profiles else None

    # The account with a player id, or None.
    def name_of(self, uuid):
        return "p%d" % uuid if "p%d" % uuid in STORE.profiles else None

    # Every account name.
    def names(self):
        return list(STORE.profiles)

    # An account without creating it.
    def try_get(self, name):
        return types.SimpleNamespace(profile=STORE.profiles[name]) if name in STORE.profiles else None

    # The summary of an account that is not loaded.
    def summary(self, name):
        return {"display_name": "Summary " + name} if name in STORE.profiles else None

    # Each account's lower-case nickname, as the real index keeps it.
    @property
    def index(self):
        return {"accounts": {n: {"nickname_lc": str(p.get("nickname", n)).lower()} for n, p in STORE.profiles.items()}}


INDEX = Index()    # the account index
ONLINE = {}        # account -> its connection, for the accounts that are online
STUBS = {    # what the real modules are replaced with
    "state_store": STORE,
    "account_store": support.stub("account_store", get_store=lambda: INDEX),
    "account_registry": support.stub("account_registry", REGISTRY=types.SimpleNamespace(
        get=lambda account: types.SimpleNamespace(gate_session=ONLINE[account]) if account in ONLINE else None)),
    "clock": support.stub("clock", time=lambda: NOW[0], strftime=time.strftime, localtime=time.gmtime),
    "features.achievements.rules": support.stub("features.achievements.rules", ACHS={1: {"task": 5}},
                                                load=lambda account: {"done": {"5": 1}}, bump=mock.Mock()),
    "features.seer_level.seer": support.stub("seer", level_in_profile=lambda profile: 3),
    "features.wardrobe.outfits": support.stub("outfits", worn_buddy_outfit=lambda profile, row: row["outfit"]),
}
MODULES = ["core.directory"] + ["features.friends." + n for n in ("relations", "gifts", "chat", "cards", "lists", "gate")]    # rebuilt
support.forget("features.achievements.rules", *MODULES)
friends_gate = support.import_with("features.friends.gate", STUBS)    # imports all the other friend modules with the stand-ins
relations, gifts, chat = friends_gate.relations, friends_gate.gifts, friends_gate.chat    # the rules, as the gate sees them
cards, lists, directory = friends_gate.cards, friends_gate.lists, friends_gate.directory    # and the cards, lists and directory


# A fresh set of accounts "p1".."p<count>", nobody online and empty caches.
def accounts(count):
    STORE.profiles.clear()
    STORE.weapons.clear()
    ONLINE.clear()
    cards._power_cache.clear()
    cards._rank_cache.update(t=0.0, infinite={}, boss={})
    cards.use_resolvers(None, None)
    NOW[0] += 100_000    # past every cache lifetime and into a new day
    for number in range(1, count + 1):
        STORE.profiles["p%d" % number] = {}


# Makes two accounts friends.
def befriend(first, second):
    relations.apply(first, second)
    relations.accept(second, first)


# The account directory.
class DirectoryTest(unittest.TestCase):
    # Hidden and unknown accounts cannot be found; names come from the profile, the loaded account or the index.
    def test_lookups(self):
        accounts(2)
        self.assertEqual((directory.uuid_of("p2"), directory.uuid_of("p9")), (2, directory.NO_UUID))
        self.assertEqual([directory.account_by_uuid(u) for u in (1, "2", 9, "x", None)], ["p1", "p2", None, None, None])
        with mock.patch.object(INDEX, "name_of", lambda uuid: "__server"):
            self.assertIsNone(directory.account_by_uuid(1))
        self.assertEqual(directory.display_name("p1", {"nickname": "Ann"}), "Ann")
        self.assertEqual(directory.display_name("p1"), "Summary p1")
        self.assertEqual(directory.display_name("p9"), "p9")
        with mock.patch.dict(INDEX.loaded, {"p1": types.SimpleNamespace(profile={"nickname": "Bo"})}):
            self.assertEqual(directory.display_name("p1"), "Bo")

    # Online shows as 0; otherwise the last logout, or a stand-in when none is saved.
    def test_presence(self):
        accounts(1)
        self.assertEqual(directory.offline_time("p1", {}), directory.LONG_AGO)
        directory.mark_logout("p1")
        self.assertEqual(directory.offline_time("p1", STORE.profiles["p1"]), NOW[0])
        ONLINE["p1"] = object()
        self.assertEqual(directory.offline_time("p1", STORE.profiles["p1"]), 0)


# Requests, notes and blocking.
class RelationsTest(unittest.TestCase):
    # Three new accounts.
    def setUp(self):
        accounts(3)

    # A request, crossing requests, and requests to oneself or nobody.
    def test_requests(self):
        self.assertEqual(relations.apply("p1", "p1"), (relations.REFUSED, False))
        self.assertEqual(relations.apply("p1", None), (relations.REFUSED, False))
        self.assertEqual(relations.apply("p1", "p2"), (relations.OK, False))
        self.assertEqual(relations.apply("p1", "p2"), (relations.OK, False))
        self.assertEqual(STORE.profiles["p1"]["friend_apply_out"], [2])
        self.assertEqual(relations.apply("p2", "p1"), (relations.OK, True))
        self.assertEqual(relations.apply("p2", "p1"), (relations.OK, False))
        self.assertIn("1", STORE.profiles["p2"]["friend_list"])
        self.assertEqual(STORE.profiles["p1"]["friend_apply_out"], [])

    # A full friend list refuses accepting; an unasked accept changes nothing.
    def test_limits(self):
        relations.apply("p2", "p1")
        STORE.profiles["p1"]["friend_list"] = {str(n): 0 for n in range(100, 100 + relations.FRIEND_LIMIT)}
        self.assertEqual(relations.accept("p1", "p2"), relations.REFUSED)
        self.assertEqual(relations.apply("p1", "p2"), (relations.REFUSED, False))
        self.assertEqual(relations.accept("p1", "p3"), relations.OK)
        self.assertEqual(relations.accept("p1", None), relations.REFUSED)

    # Accept all, refuse and refuse all also withdraw the other side's outgoing requests.
    def test_answering(self):
        relations.apply("p2", "p1")
        relations.apply("p3", "p1")
        self.assertEqual(relations.refuse("p1", 2), "p2")
        self.assertIsNone(relations.refuse("p1", 99))
        self.assertEqual(STORE.profiles["p2"]["friend_apply_out"], [])
        relations.apply("p2", "p1")
        self.assertEqual(sorted(relations.accept_all("p1")), ["2", "3"])
        relations.delete("p1", "p3")
        self.assertEqual(relations.delete("p1", None), relations.REFUSED)
        relations.apply("p3", "p1")
        self.assertEqual(relations.refuse_all("p1"), ["3"])
        self.assertEqual(STORE.profiles["p3"]["friend_apply_out"], [])

    # Notes are only for friends and are cut; blocking ends the friendship and stops requests silently.
    def test_notes_and_blocking(self):
        self.assertEqual(relations.set_note("p1", 2, "x"), relations.REFUSED)
        befriend("p1", "p2")
        relations.set_note("p1", 2, "a" * 20)
        self.assertEqual(len(STORE.profiles["p1"]["friend_notes"]["2"]), relations.NOTE_MAX_LENGTH)
        self.assertEqual(relations.block("p1", "p1"), relations.REFUSED)
        self.assertEqual(relations.block("p1", "p2"), relations.OK)
        self.assertEqual(STORE.profiles["p2"]["friend_list"], {})
        self.assertEqual(relations.apply("p2", "p1"), (relations.OK, False))
        self.assertNotIn("2", STORE.profiles["p1"].get("friend_apply_in", {}))
        self.assertEqual(relations.unblock("p1", 2), relations.OK)
        STORE.profiles["p1"]["friend_blacklist"] = list(range(100, 100 + relations.BLOCK_LIMIT))
        self.assertEqual(relations.block("p1", "p3"), relations.REFUSED)


# Gifts and chat.
class GiftsAndChatTest(unittest.TestCase):
    # Two friends and a stranger, with the chat history in a temporary folder.
    def setUp(self):
        accounts(3)
        befriend("p1", "p2")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(chat, "PATH", os.path.join(folder.name, "chat.json"))
        patcher.start()
        self.addCleanup(patcher.stop)

    # One gift per friend a day; a gift stays claimable into the next day; claims pay only up to the daily limit.
    def test_gifts(self):
        self.assertEqual(gifts.send("p1", "p3"), (relations.REFUSED, False))
        self.assertEqual(gifts.send("p1", "p2"), (relations.OK, True))
        self.assertEqual(gifts.send("p1", "p2"), (relations.REFUSED, False))
        self.assertEqual(gifts.status("p1")[1:], ({2: 1}, 1))
        NOW[0] += 100_000
        self.assertEqual(gifts.status("p2")[0], [1])
        self.assertEqual(gifts.claim("p2", 1), (relations.OK, True))
        self.assertEqual(gifts.claim("p2", 1), (relations.OK, False))
        STORE.profiles["p2"]["friend_presents"].update(can_receive=[1], received=gifts.PAID_PER_DAY)
        self.assertEqual(gifts.claim("p2", 1), (relations.OK, False))

    # Messages are numbered per pair, old ones are dropped and pages end at the asked number.
    def test_chat(self):
        self.assertIsNone(chat.send("p1", "p3", "hi"))
        self.assertEqual(chat.history_page("p1", 2, None, 5), [])
        with mock.patch.object(chat, "HISTORY_LENGTH", 3):
            numbers = [chat.send("p1", "p2", str(n))["idx"] for n in range(5)]
        self.assertEqual(numbers, [1, 2, 3, 4, 5])
        self.assertEqual([m["idx"] for m in chat.history_page("p2", 1, None, None)], [3, 4, 5])
        self.assertEqual([m["idx"] for m in chat.history_page("p2", 1, 4, 1)], [4])


# Cards and lists.
class CardsTest(unittest.TestCase):
    # Four accounts; p2 has characters, weapons and scores.
    def setUp(self):
        accounts(4)
        STORE.profiles["p2"].update(nickname="Bea", buddy_progress={"7": {"lv": 9}, "8": {}}, assist_buddy_list=[7, 0, 99],
                                    buddy_spine={"buddy_id": 7, "boss_fight_id": 4},
                                    infinite_scores={"1": {"score": 50}, "bad": {"score": 1}},
                                    boss_fight_pass_times={"3": 12, "4": 0})
        STORE.weapons["p2"] = {1: {"weapon_id": 500, "lv": 2, "break_lv": 1}}

    # Higher scores and shorter boss times rank first.
    def test_card_and_ranks(self):
        INDEX.volatile = {"p1": {"scores": {"infinite": {"1": {"score": 40}}, "boss": {"3": 30}}},
                          "p2": {"scores": {"infinite": {"1": {"score": 50}}, "boss": {"3": 12}}}}
        self.addCleanup(setattr, INDEX, "volatile", {})
        card = lists.card_of("p1", 2)
        self.assertEqual(card["infinte_data"], [{"id": 1, "rank": 1, "score": 50}])
        self.assertEqual(card["boss_fight_data"], [{"id": 3, "rank": 1, "time": 12}])
        self.assertEqual((card["name"], card["equip_num"], card["achievement_num"], card["friend_status"]), ("Bea", 1, 1, 0))
        shown = card["buddy_show_info"]
        self.assertEqual([c["id"] for c in shown["assist_buddys"]], [7, 0, 0])
        self.assertEqual(card["buddy_spine_info"]["boss_fight_id"], 4)
        self.assertIsNone(lists.card_of("p1", 99))

    # Power is cached and failures show 0; the worn outfit falls back to the saved one.
    def test_resolvers(self):
        build = mock.Mock(return_value={"power": 80})
        cards.use_resolvers(lambda profile, c: 0, lambda account, c: cards.power_of(account, c, build))
        snapshot = cards.character_snapshot({"worn_fashions": {"7": 55}}, 7, "p2")
        self.assertEqual((snapshot["power"], snapshot["fashion"]), (80, 55))
        cards.character_snapshot({}, 7, "p2")
        self.assertEqual(build.call_count, 1)
        cards.use_resolvers(mock.Mock(side_effect=KeyError), mock.Mock(side_effect=KeyError))
        self.assertEqual(cards.character_snapshot({}, 8, "p2")["power"], 0)
        self.assertEqual((cards.worn_outfit({7: {"outfit": 3}}, {}, 7), cards.worn_outfit({}, {}, 7)), (3, 0))
        self.assertEqual(cards.power_of("p2", 99, build), 0)

    # Unreadable weapons or achievements count as none.
    def test_unreadable_counts(self):
        with mock.patch.object(STORE, "list_instances", side_effect=OSError), \
                mock.patch.object(cards.achievements, "load", side_effect=OSError):
            card = lists.card_of("p1", 2)
        self.assertEqual((card["equip_num"], card["achievement_num"]), (0, 0))

    # A sheet needs the character and its weapon.
    def test_character_sheet(self):
        character = dict.fromkeys(("id", "lv", "break_lv", "advance", "fashion", "exp", "lSkill", "favor_lv", "favor_exp",
                                   "talent_lv", "puzzle_graph"), 1)
        sheet = cards.character_sheet("p2", 7, lambda a, c: dict(character, weapon=1))
        self.assertEqual(sheet["weapon_info"]["id"], 500)
        for build in (lambda a, c: None, lambda a, c: dict(character, weapon=0), lambda a, c: dict(character, weapon=2)):
            self.assertIsNone(cards.character_sheet("p2", 7, build))
        self.assertIsNone(cards.character_sheet("p2", 99, mock.Mock()))

    # Search, suggestions, the request list and the friend and block lists.
    def test_lists(self):
        self.assertEqual([c["uuid"] for c in lists.search("p1", uuid=2, name="bea")], [2])
        self.assertEqual(lists.search("p1", uuid=1), [])
        relations.block("p3", "p1")
        self.assertEqual(lists.search("p1", uuid=3), [])
        self.assertEqual(sorted(c["uuid"] for c in lists.suggestions("p1")), [2, 4])
        with mock.patch.object(lists, "SUGGESTION_COUNT", 1):
            self.assertEqual(len(lists.suggestions("p1")), 1)
        relations.apply("p2", "p1")
        NOW[0] += 5
        relations.apply("p4", "p1")
        STORE.profiles["p1"].setdefault("friend_apply_in", {})["99"] = NOW[0]    # an account that no longer exists
        STORE.profiles["p1"]["friend_apply_out"] = [4]
        waiting = lists.requests("p1")
        self.assertEqual([(c["uuid"], c["friend_status"]) for c in waiting], [(4, relations.APPLIED), (2, relations.APPLY)])
        self.assertEqual(lists.search("p1", uuid=4)[0]["friend_status"], relations.APPLIED)
        relations.accept("p1", "p2")
        relations.block("p1", "p4")
        friends, blocked = lists.friends_and_blocked("p1")
        self.assertEqual(([c["uuid"] for c in friends], [c["uuid"] for c in blocked]), ([2], [4]))
        self.assertEqual(lists.search("p1", uuid=2)[0]["friend_status"], relations.FRIEND)


# A stand-in connection that records what is sent to it.
class Player:
    client_channel = "global"    # the English game, the usual case

    # A connection of `account_id` with nothing recorded.
    def __init__(self, account_id):
        self.account_id = account_id    # whose connection it is
        self.events = []                # what happened, as (kind, detail), kept in order because order matters
        self.friends = None             # its friend screen, which other players' gifts update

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


# The messages, with p1 and p2 online.
class MessagesTest(unittest.TestCase):
    GIFTS, STATUS = "gs2c_friend_persent_data", "gs2c_update_recommend_player_status"    # the messages sent most

    # Three accounts; p1's and p2's connections, each with its friend screen.
    def setUp(self):
        accounts(3)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(chat, "PATH", os.path.join(folder.name, "chat.json"))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.players, self.routers, self.granted = {}, {}, []
        for account in ("p1", "p2"):
            player, router = Player(account), Router()
            services = friends_gate.FriendsServices(
                character_catalog={}, build_character=lambda a, c: None,
                grant_items=lambda items, **options: self.granted.append((items, options)),
                push_achievement_progress=lambda kinds: None)
            player.friends = friends_gate.Friends(player, services)
            player.friends.register(router)
            self.players[account], self.routers[account] = player, router
            ONLINE[account] = player

    # Sends one request from `account`; returns (what it got, what the other online player got).
    def ask(self, account, name, **body):
        for player in self.players.values():
            player.events.clear()
        self.assertTrue(self.routers[account].dispatch(Request(name, 1, 1, body)))
        other = "p2" if account == "p1" else "p1"
        return self.players[account].sent(), self.players[other].sent()

    # Setting up the friend screen is enough for cards and boards to know a character's power.
    # It showed 0 until someone had sent a friend message.
    # The resolvers are cleared in setUp, so these ones were installed by register.
    def test_power_is_known_before_any_friend_message(self):
        STORE.profiles["p1"]["buddy_progress"] = {"7": {}}    # p1 owns character 7
        cards.use_resolvers(None, None)
        services = friends_gate.FriendsServices(
            character_catalog={}, build_character=lambda a, c: {"power": 80}, grant_items=lambda *args, **kwargs: None,
            push_achievement_progress=lambda kinds: None)
        friends_gate.Friends(self.players["p1"], services).register(Router())
        self.assertEqual(cards.character_snapshot({}, 7, "p1")["power"], 80)

    # Requests tell the other player; crossing requests too.
    def test_requests(self):
        self.assertEqual(self.ask("p1", "c2gs_apply_newfriend", target_uuid=2), (["reply"], []))
        self.assertEqual(self.ask("p2", "c2gs_apply_newfriend", target_uuid=1), (["reply"], [self.STATUS]))
        self.assertEqual(self.ask("p1", "c2gs_delete_friend", target_uuid=2), (["reply"], [self.STATUS]))
        self.ask("p2", "c2gs_apply_newfriend", target_uuid=1)
        self.assertEqual(self.ask("p1", "c2gs_accept_newfriend", target_uuid=2), (["reply"], [self.STATUS]))
        self.ask("p1", "c2gs_delete_friend", target_uuid=2)
        self.ask("p2", "c2gs_apply_newfriend", target_uuid=1)
        self.assertEqual(self.ask("p1", "c2gs_refuse_newfriend", target_uuid=2), (["reply"], [self.STATUS]))
        self.ask("p2", "c2gs_apply_newfriend", target_uuid=1)
        self.assertEqual(self.ask("p1", "c2gs_refuse_all_newfriend"), (["reply"], [self.STATUS]))
        self.ask("p2", "c2gs_apply_newfriend", target_uuid=1)
        self.assertEqual(self.ask("p1", "c2gs_accept_all_newfriend"), (["reply"], [self.STATUS]))

    # Every list and card message answers; unknown ids get no answer.
    def test_screens(self):
        self.assertEqual(self.ask("p1", "c2gs_get_friendlist")[0], ["reply", self.GIFTS])
        self.assertEqual(self.ask("p1", "c2gs_get_applylist")[0], ["reply"])
        self.assertEqual(self.ask("p1", "c2gs_search_role", target_uuid=2)[0], ["reply"])
        self.assertEqual(self.ask("p1", "c2gs_get_role_snapinfo", target_uuid=2)[0], ["reply"])
        self.assertEqual(self.ask("p1", "c2gs_get_role_snapinfo", target_uuid=9)[0], [])
        self.assertEqual(self.ask("p1", "c2gs_get_friendinfo", target_uuid=2)[0], ["reply"])
        self.assertEqual(self.ask("p1", "c2gs_get_friendinfo", target_uuid=9)[0], [])
        self.assertEqual(self.ask("p1", "c2gs_flush_recommendlist")[0], ["reply", "gs2c_recommendlist"])
        self.assertEqual(self.ask("p1", "c2gs_get_role_buddy_info", target_uuid=2, buddy_id=7)[0], ["reply"])
        self.assertEqual(self.ask("p1", "c2gs_get_role_buddy_info")[0], ["reply"])
        with mock.patch.object(cards, "character_sheet", return_value={"id": 7}):
            self.ask("p1", "c2gs_get_role_buddy_info", target_uuid=2, buddy_id=7)
        self.assertEqual(self.players["p1"].events[-1], ("reply", {"errcode": 0, "buddy_info": {"id": 7}}))
        for name in ("c2gs_set_friend_note", "c2gs_blacklist_role", "c2gs_blacklist_remove_role"):
            self.assertEqual(self.ask("p1", name, target_uuid=2)[0], ["reply"])

    # A gift pays the sender, updates the friend and gives the points before the answer.
    def test_gifts(self):
        befriend("p1", "p2")
        got, other = self.ask("p1", "c2gs_present_friend_reward", target_uuid=2)
        self.assertEqual((got, other), ([self.GIFTS, "reply"], ["gs2c_add_friend_persent", self.GIFTS]))
        self.assertEqual(self.granted, [([(gifts.REWARD_ITEM, gifts.REWARD_COUNT)], {"source_system_id": 2})])
        self.ask("p2", "c2gs_get_present_reward", target_uuid=1)
        self.assertEqual(self.granted[-1][0], [(gifts.REWARD_ITEM, 2 * gifts.REWARD_COUNT)])
        self.ask("p1", "c2gs_one_click_claim_all_reward", uuid_list=[2])
        self.assertEqual(self.ask("p1", "c2gs_present_friend_reward")[0], [self.GIFTS, "reply"])
        self.assertEqual(self.players["p1"].events[-2], ("reply", {"errcode": 1}))

    # Chat reaches an online friend; refused messages reach nobody; failures to tell others are only logged.
    def test_chat_and_failures(self):
        befriend("p1", "p2")
        info = "gs2c_friend_chat_info"
        self.assertEqual(self.ask("p1", "c2gs_friend_chat_msg", target_uuid=2, chat_msg={"msg": "hi"}), (["reply"], [info]))
        self.assertEqual(self.ask("p1", "c2gs_private_chat_friend", target_uuid=2, chat_msg="yo"), (["reply"], [info]))
        self.assertEqual(self.ask("p1", "c2gs_friend_chat_msg", target_uuid=2), (["reply"], []))
        self.assertEqual(self.ask("p1", "c2gs_private_chat_friend", target_uuid=3), (["reply"], []))
        self.assertEqual(self.ask("p1", "c2gs_get_friend_chat_record", target_uuid=2)[0], ["reply"])
        self.assertEqual(self.ask("p1", "c2gs_get_friend_chat_record")[0], ["reply"])
        self.players["p2"].push = mock.Mock(side_effect=RuntimeError("gone"))
        self.assertEqual(self.ask("p1", "c2gs_private_chat_friend", target_uuid=2, chat_msg="?")[0], ["reply"])
        self.players["p2"].friends.push_gifts = mock.Mock(side_effect=RuntimeError("gone"))
        self.assertIn("reply", self.ask("p1", "c2gs_present_friend_reward", target_uuid=2)[0])
        del ONLINE["p2"]
        self.assertEqual(self.ask("p1", "c2gs_private_chat_friend", target_uuid=2, chat_msg="?"), (["reply"], []))
        with mock.patch.object(gifts, "status", side_effect=RuntimeError("broken")):
            self.assertEqual(self.ask("p1", "c2gs_get_friendlist")[0], ["reply"])


if __name__ == "__main__":
    unittest.main()
