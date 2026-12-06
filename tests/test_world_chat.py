# Tests of World chat (features/world_chat), with stand-ins for the account, level and storage modules.

import unittest
from unittest import mock

import support
from core.router import Request, Router

# Only what World chat takes from these modules: made-up values that the tests can recognise.
DIRECTORY = support.stub("directory", DEFAULT_AVATAR=7, uuid_of=lambda account: "uuid-" + account,
                       display_name=lambda account, profile: profile.get("nickname") or account)
# A level read the way the real module reads it: from the account, 1 for a new one.
SEER = support.stub("seer", level_in_profile=lambda profile: profile.get("level", 1))
STORE = support.ProfileStore()    # stands in for the saved accounts
# The real rules and the real gate side, each given the stand-ins it imports.
rules = support.import_with("features.world_chat.rules", {"features.seer_level.seer": SEER, "state_store": STORE})
chat_gate = support.import_with("features.world_chat.gate", {"state_store": STORE})    # tested with the rules
rules.directory = chat_gate.directory = DIRECTORY    # the stand-in account directory, for these two modules only


# The channel rules.
class ChannelsTest(unittest.TestCase):
    # A fresh set of channels per test, so that tests cannot see each other's members.
    def setUp(self):
        self.channels = rules.Channels()

    # Players who ask for any channel meet in the first one.
    def test_any_channel_is_the_first_with_room_and_is_kept(self):
        self.assertEqual(self.channels.join("a", "A"), (rules.OK, 1, 1))
        self.assertEqual(self.channels.join("b", "B"), (rules.OK, 1, 2))
        self.assertEqual(self.channels.join("a", "A"), (rules.OK, 1, 2))

    # A player is in one channel at a time.
    def test_choosing_a_channel_moves_the_player(self):
        self.channels.join("a", "A")
        self.assertEqual(self.channels.join("a", "A", 999), (rules.OK, 999, 1))
        self.assertEqual(self.channels.recipients("a"), ["A"])
        self.assertEqual(self.channels.join("b", "B"), (rules.OK, 1, 1))

    # Numbers outside the game's range are refused and change nothing.
    def test_channels_out_of_range_are_refused(self):
        for number in (-1, 1000):
            self.assertEqual(self.channels.join("a", "A", number), (rules.REFUSED, 0, 0))
        self.assertEqual(self.channels.channel_of("a"), rules.NO_CHANNEL)

    # A full channel takes nobody new, keeps its own members, and is skipped by "any channel".
    def test_a_full_channel(self):
        for index in range(rules.CHANNEL_CAPACITY):
            self.channels.join(str(index), index, 1)
        self.assertEqual(self.channels.join("late", "L", 1)[0], rules.REFUSED)
        self.assertEqual(self.channels.join("late", "L"), (rules.OK, 2, 1))
        self.assertEqual(self.channels.join("0", 0, 1)[0], rules.OK)

    # With every channel full, joining fails.
    def test_no_free_channel(self):
        with mock.patch.object(rules, "MAX_CHANNELS", 1), mock.patch.object(rules, "CHANNEL_CAPACITY", 1):
            self.channels.join("a", "A")
            self.assertEqual(self.channels.join("b", "B"), (rules.REFUSED, 0, 0))

    # A late close of an old connection must not remove the player's new one.
    def test_only_the_current_connection_can_leave(self):
        self.channels.join("a", "new")
        self.channels.leave("a", "old")
        self.assertEqual(self.channels.recipients("a"), ["new"])
        self.channels.leave("a", "new")
        self.assertEqual(self.channels.recipients("a"), [])

    # The refusals: no channel, empty, too long, and too soon after the last message.
    def test_which_messages_are_accepted(self):
        clock = [100.0]
        with mock.patch.object(rules.time, "monotonic", lambda: clock[0]):
            self.assertEqual(self.channels.accept_message("a", "hi"), (rules.REFUSED, ""))
            self.channels.join("a", "A")
            for text in ("", "  \n ", None, "x" * (rules.MAX_MESSAGE_LENGTH + 1)):
                self.assertEqual(self.channels.accept_message("a", text)[0], rules.REFUSED)
            self.assertEqual(self.channels.accept_message("a", " a\x01b\tc "), (rules.OK, "ab\tc"))
            clock[0] += rules.SEND_COOLDOWN - 0.1
            self.assertEqual(self.channels.accept_message("a", "soon")[0], rules.REFUSED)
            clock[0] += 0.1
            self.assertEqual(self.channels.accept_message("a", "later"), (rules.OK, "later"))


# A stand-in connection that records what is sent to it.
class Player:
    client_channel = "global"    # the English game, the usual case

    # `account_id` tells the players apart; `broken` makes every delivery to this player fail.
    def __init__(self, account_id, broken=False):
        self.account_id = account_id    # the name the channels know this player by
        self.broken = broken    # off unless a test needs a failing delivery
        self.events = []        # what was sent and logged, as (kind, detail), in order

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a delivered message, or fails when `broken`.
    def push(self, name, body):
        if self.broken:
            raise RuntimeError("broken")
        self.events.append((name, body))

    # Records an answer.
    def reply(self, request, body):
        self.events.append(("reply", body))

    # The recorded details of one kind.
    def of(self, kind):
        return [detail for name, detail in self.events if name == kind]


# The messages, with two or three stand-in connections sharing fresh channels.
class WorldChatTest(unittest.TestCase):
    # Fresh channels for every test.
    def setUp(self):
        rules.CHANNELS = rules.Channels()
        STORE.profiles.clear()

    # At login chat is open; a failure is only logged.
    def test_status(self):
        player, _router, chat = self.connect("a")
        chat.push_status()
        self.assertIn(("gs2c_chat_data", {"chat_status": 1}), player.events)
        player.push = mock.Mock(side_effect=RuntimeError("gone"))
        chat.push_status()
        self.assertIn("failed", player.events[-1][1])

    # A connection with its own router, set up as the server does it.
    def connect(self, name, **options):
        player, router = Player(name, **options), Router()
        chat = chat_gate.WorldChat(player, lambda: 3)
        chat.register(router)
        return player, router, chat

    # Sends one request through the player's router.
    def ask(self, router, name, **body):
        self.assertTrue(router.dispatch(Request(name, 1, 1, body)))

    # The sender is answered first, everyone in the channel gets the message, and a failing delivery stops nobody else.
    def test_a_message_reaches_the_whole_channel(self):
        first, first_router, _chat = self.connect("a")
        broken, broken_router, _chat = self.connect("b", broken=True)
        third, third_router, _chat = self.connect("c")
        for router in (first_router, broken_router, third_router):
            self.ask(router, "c2gs_join_word_channel")
        self.ask(first_router, "c2gs_word_chat_msg", chat_msg={"msg": "hello", "type": 2})
        self.assertEqual(first.of("reply")[-1], {"errcode": 0})
        self.assertLess(first.events.index(("reply", {"errcode": 0})), [kind for kind, _ in first.events].index("gs2c_word_chat_info"))
        received = third.of("gs2c_word_chat_info")[0]["chat_info"]
        self.assertEqual(received["msg"], {"type": 2, "msg": "hello", "role_uuid": "uuid-a"})
        self.assertEqual(received["speaker"]["icon"], 7)
        self.assertTrue(any("delivery failed" in line for line in first.of("log")))

    # A refused message is answered and delivered to nobody.
    def test_a_refused_message_goes_nowhere(self):
        player, router, _chat = self.connect("a")
        self.ask(router, "c2gs_word_chat_msg")
        self.assertEqual(player.of("reply"), [{"errcode": rules.REFUSED}])
        self.assertEqual(player.of("gs2c_word_chat_info"), [])

    # The online number comes from the server, and leaving empties the channel.
    def test_online_count_and_leave(self):
        player, router, chat = self.connect("a")
        self.ask(router, "c2gs_chat_online_num")
        self.assertEqual(player.of("reply")[-1], {"errcode": 0, "online_num": 3})
        self.ask(router, "c2gs_join_word_channel", channel_id=5)
        chat.leave()
        self.assertEqual(rules.CHANNELS.channel_of("a"), rules.NO_CHANNEL)


if __name__ == "__main__":
    unittest.main()
