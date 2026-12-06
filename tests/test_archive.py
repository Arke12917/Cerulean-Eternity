# Tests of the Archive menu (features/archive), with made-up catalogs.

import unittest
from unittest import mock

import support
from core.router import Request, Router

# Made-up catalogs, one per data file. Glossary: 1 opens by stage 100, 2 is open from the start, 3 never opens.
FILES = {
    "world_dictionary_ids.json": {"entries": [{"id": 1, "node_id": 100}, {"id": 2}, {"id": 3, "permalock": True}]},
    "album_ids.json": {"entries": [{"id": 11, "node_id": 100}, {"id": 12}]},
    "story_recap_ids.json": {"entries": [{"id": 21, "node_id": 200}]},
    "enemy_intel_ids.json": {"ids": [31, 32]},
    "buddy_voice_ids.json": {"by_buddy": {"7": [701, 702], "8": [801]}},
    "buddy_voice_favor_gates.json": {"voice_id_favor_lv": {"702": 3}},
}
MARKS = ("mark_concern_net_read", "mark_world_dic_read", "mark_enemy_intel_read", "mark_story_recap_read", "mark_album_read",
         "mark_equip_archive_read", "mark_puzzle_read")    # the storage functions that save read marks, one per kind the server saves


# A storage stand-in whose functions record what they are called with, as (function, arguments).
def recording_store():
    store = support.stub("state_store", calls=[])
    for name in MARKS + ("mark_teaching_finished", "mark_buddy_voice_read", "mark_buddy_archive_read", "mark_world_dic_unlocked",
                         "compendium_clear_red"):
        setattr(store, name, lambda *args, name=name: store.calls.append((name, args)))
    return store


STORE = recording_store()    # stands in for the saved accounts
STORE.get_puzzle_archive_ids = lambda account: [980002, 980001]    # the marks the made-up account has ever had
STORE.get_puzzle_read_ids = lambda account: [980001]    # the made-up account opened the page of mark 980001 only
GAMEDATA = support.stub("gamedata", DATA_DIR="data", read_json=lambda path: FILES[path.replace("\\", "/").split("/")[-1]])    # the files
COMPENDIUM = support.stub("compendium", list_payload=lambda account: [{"id": 5, "red_status": True}])    # the collectibles
# The real rules and gate side, each given the stand-ins it imports.
rules = support.import_with("features.archive.rules", {"state_store": STORE, "gamedata": GAMEDATA})
archive_gate = support.import_with("features.archive.gate", {"state_store": STORE, "features.archive.compendium": COMPENDIUM})    # tested with the rules


# The unlock and "new" rules.
class RulesTest(unittest.TestCase):
    # Stage unlocks, story unlocks and the locked-forever entry.
    def test_glossary(self):
        listed = rules.glossary_list(finished_nodes={100}, story_unlocked={3, 2}, read=set())
        self.assertEqual([(entry["id"], entry["lock_state"], entry["red_state"]) for entry in listed],
                         [(1, False, True), (2, False, True), (3, True, False)])
        self.assertTrue(rules.glossary_list(set(), set(), set())[0]["lock_state"])

    # The login list and the single-entry update give the same entry the same dot; a read entry has none.
    def test_glossary_dot_is_the_same_in_the_list_and_the_update(self):
        for finished, story, read in (({100}, set(), set()), (set(), {3}, set()), ({100}, {2}, {1})):
            listed = {entry["id"]: entry for entry in rules.glossary_list(finished, story, read)}
            for entry_id, entry in listed.items():
                self.assertEqual(entry, rules.glossary_entry(entry_id, finished, story, read))
        self.assertFalse(rules.glossary_list({100}, set(), {1})[0]["red_state"])
        self.assertEqual(rules.glossary_entry(1, {100}, set(), set()), {"id": 1, "lock_state": False, "red_state": True})
        self.assertFalse(rules.glossary_entry(3, set(), {3}, set())["red_state"])

    # Album and recaps open by stage; read ones lose the dot.
    def test_stage_gated_catalogs(self):
        listed = rules.stage_gated_list(rules.ALBUM_NODE_GATE, set(), {12})
        self.assertEqual([(entry["id"], entry["lock_state"], entry["red_state"]) for entry in listed],
                         [(11, True, False), (12, False, False)])

    # Voice lines with an affection level appear only once reached, and each character is looked up once.
    def test_voice_lines(self):
        asked = []

        # Records each lookup; every character is at affection level 2.
        def affection(buddy_id):
            asked.append(buddy_id)
            return 2

        self.assertEqual([entry["voice_id"] for entry in rules.voice_list({801}, affection)], [701, 801])
        self.assertEqual(asked, [7])
        self.assertEqual(len(rules.voice_list(set(), lambda buddy_id: 3)), 3)

    # Weapon pages are listed once per weapon; enemy pages open once met.
    def test_weapon_and_enemy_pages(self):
        self.assertEqual(rules.weapon_list([5, 4, 5], {4}), [{"id": 4, "red_state": False}, {"id": 5, "red_state": True}])
        first, second = rules.enemy_list({31}, set())
        self.assertEqual((first["lock"], first["red_state"], second["lock"], second["red_state"]), (False, True, True, False))

    # Every mark the player has had is listed, so the game shows it as obtained.
    # It said "Not Obtained" for all marks before; a page not opened yet is new.
    def test_puzzle_pages(self):
        self.assertEqual(rules.puzzle_list([980002, 980001, 980002], {980001}),
                         [{"id": 980001, "red_state": False}, {"id": 980002, "red_state": True}])
        self.assertEqual(rules.puzzle_list([], set()), [])

    # A broken data file leaves an empty catalog instead of stopping the server.
    def test_unreadable_catalog(self):
        with mock.patch.object(rules.gamedata, "read_json", side_effect=OSError("gone")):
            self.assertEqual(rules._load("x.json", "test catalog", lambda data: data, []), [])


# A stand-in connection that records what is sent to it.
class Player:
    account_id = "a"              # any logged-in account
    client_channel = "global"     # the English game, the usual case

    # Starts with nothing recorded.
    def __init__(self):
        self.events = []    # what happened, as (kind, detail), kept in order

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a message sent to the game.
    def push(self, name, body):
        self.events.append((name, body))

    # Records an answer.
    def reply(self, request, body):
        self.events.append(("reply", body))

    # The recorded details of one kind.
    def of(self, kind):
        return [detail for name, detail in self.events if name == kind]


# The messages, with a stand-in connection and battle.
class ArchiveTest(unittest.TestCase):
    # A fresh Archive with its messages registered, no battle, and nothing saved.
    def setUp(self):
        STORE.calls.clear()
        self.player, self.router, self.battle = Player(), Router(), None
        self.archive = archive_gate.Archive(self.player, [7, 8], lambda: self.battle)
        self.archive.register(self.router)

    # Sends one request and returns its answer.
    def ask(self, name, **body):
        self.assertTrue(self.router.dispatch(Request(name, 1, 1, body)))
        return self.player.of("reply")[-1]

    # Single marks save by kind; unknown kinds and missing ids save nothing.
    def test_single_read_marks(self):
        for kind in range(10):
            self.assertEqual(self.ask("c2gs_click_action", arch_type=kind, id=40), {"errcode": 0})
        self.ask("c2gs_click_action", arch_type=rules.ALBUM)
        self.assertEqual([name for name, _args in STORE.calls], list(MARKS))    # MARKS is in the order of the kinds' numbers

    # The mark pages are sent at login, from the marks the account has ever had and the pages it opened.
    def test_push_puzzle_pages(self):
        self.archive.push_puzzle_pages()
        self.assertEqual(self.player.of("gs2c_puzzle_arch_list"), [
                         {"puzzle_arch_list": [{"id": 980001, "red_state": False}, {"id": 980002, "red_state": True}]}])

    # Batches save every id, but only for the batched kinds.
    def test_batched_read_marks(self):
        for kind in range(10):
            self.ask("c2gs_batch_click_action", arch_type=kind, id_list=[1, 2])
        self.assertEqual(len(STORE.calls), 2 * len(rules.MARKED_IN_BATCHES))

    # A tutorial finished during a battle reaches the battle; its failure is logged and the answer still sent.
    def test_guide_during_a_battle(self):
        STORE.bump_guide_completed = lambda account, guide: 2
        heard = []
        self.battle = support.stub("battle", gate_calls=support.stub("calls", on_guide_completed=heard.append))
        self.ask("c2gs_complete_guide", id=9)
        self.assertEqual(heard, [9])
        self.battle = support.stub(
            "battle", gate_calls=support.stub("calls", on_guide_completed=mock.Mock(side_effect=RuntimeError("broken"))))
        self.assertEqual(self.ask("c2gs_complete_guide", id=9), {"errcode": 0})
        self.assertTrue(any("hand-off failed" in line for line in self.player.of("log")))

    # The remaining marks save what they name.
    def test_other_marks(self):
        self.ask("c2gs_complete_teaching", id=3)
        self.ask("c2gs_read_buddy_voice", voice_id=701)
        self.ask("c2gs_read_buddy_voice")
        self.ask("c2gs_buddy_archives_change", id=7, archive_id=2)
        self.ask("c2gs_buddy_archives_change", id=7)
        self.ask("c2gs_click_collection_id", collection_id=5)
        self.ask("c2gs_click_collection_id")
        self.ask("c2gs_sign_out_collection_ui")
        self.assertEqual(STORE.calls, [("mark_teaching_finished", ("a", 3)), ("mark_buddy_voice_read", ("a", 701)),
                                       ("mark_buddy_archive_read", ("a", 2)), ("compendium_clear_red", ("a", 5)),
                                       ("compendium_clear_red", ("a", None))])

    # A new collectible sends its page and a reward; an owned one only the reward.
    def test_collectibles(self):
        STORE.compendium_add = lambda account, collectible: collectible == 5
        self.assertTrue(self.archive.grant_collection(5))
        self.assertFalse(self.archive.grant_collection(6))
        self.assertEqual([name for name, _ in self.player.events if name.startswith("gs2c_")],
                         ["gs2c_chapter_collection_data", "gs2c_award_record", "gs2c_award_record"])

    # One page failing to load is logged and does not stop the next one.
    def test_a_failing_list_is_only_logged(self):
        self.archive.push_collections()
        with mock.patch.object(archive_gate.compendium, "list_payload", side_effect=RuntimeError("broken")):
            self.archive.push_collections()
        self.archive.push_enemy_encountered(31)
        self.assertEqual([name for name, _ in self.player.events if name.startswith("gs2c_")],
                         ["gs2c_chapter_collection_list", "gs2c_enemy_information_data"])


if __name__ == "__main__":
    unittest.main()
