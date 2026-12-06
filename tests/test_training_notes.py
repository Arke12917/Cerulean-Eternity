# Tests of the training room and the achievement notes of a fight (boss_challenge/fight_training, achievements/fight_notes).

import types
import unittest
from unittest import mock

import support

# The made-up room map of the first chapter: room 2 of floor 1 is room 40.
MAP_CONNECT = {1: {2: {"logic_num": 40}}}
# The made-up room map of chapter 3: room 3 of floor 7 is room 50.
CH3_MAP = {7: {3: {"logic_num": 50}}}
# The made-up chapter 3 file: node 6 ends in room 50, node 7 in room 51.
CH3_FILE = {"nodes": {"6": {"last_room_id": 50}, "7": {"last_room_id": 51}}}
# The made-up counters, which record what the achievements count.
BUMPED = []
# The made-up storage: the account has finished node 6.
STORE = mock.Mock()
STORE.get_finished_node_ids.return_value = [6]
# The made-up modules the two classes import.
STUBS = {
    "features.story_data.chapter2": support.stub("features.story_data.chapter2", STORY=types.SimpleNamespace(map_connect={})),
    "features.story_data.chapter3": support.stub("features.story_data.chapter3", STORY=types.SimpleNamespace(map_connect=CH3_MAP)),
    "features.fight_rooms.data": support.stub("features.fight_rooms.data", MAP_CONNECT=MAP_CONNECT, CHAPTER3_FILE=CH3_FILE),
    "features.achievements.rules": support.stub(
        "features.achievements.rules", bump=lambda account, key, amount=1: BUMPED.append((key, amount)), UNHIT_PAIRS=[(900, 5)]),
    "features.boss_challenge.data": support.stub("features.boss_challenge.data", STAGES={30: {"training": True}, 31: {}}),
    "state_store": STORE,
    "core.seri": support.stub("core.seri", pack=lambda *args: args, unpack=lambda text: text),
}
# The modules of the two classes, which are forgotten around the import.
MODULES = ["features.boss_challenge.fight_training", "features.achievements.fight_notes"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    fight_training = support.import_with("features.boss_challenge.fight_training", STUBS)    # the training room module
    fight_notes = support.import_with("features.achievements.fight_notes", STUBS)    # the achievement notes module
support.forget(*MODULES)


# A made-up fight session holding what the two classes read.
class FakeFight(support.RecordingPlayer):
    _TRAIN_FILL_COMBO_VAR = "combo"    # the marker that fills the combo meter
    _TRAIN_FILL_ULT_MAGIC = 4032992    # the magic that fills an ultimate

    # Starts in a training stage with hero 1 (buddy 11) and no gate session.
    def __init__(self):
        super().__init__("a")
        self.current_point_id = 30    # the stage
        self.current_floor_id = 1    # the floor
        self.current_room_num = 2    # the room
        self.hero_uuid = 1    # the hero
        self._hero_uuid_to_buddy_id = {1: 11}    # the heroes
        self._died_hero_uuids = set()    # the heroes that died
        self._revived_hero_uuids = set()    # the heroes revived
        self._damage_tally = {}    # the damage by hero and kind
        self._hero_hit_magics = {}    # the magics that hit heroes
        self._scene_enemy_ids = (900,)    # the enemies of the scene
        self._ch3_node_id = None    # the chapter 3 node
        self._train = fight_training.TrainingRoom(self)._train_new(False)    # the damage meter
        self.combat = mock.Mock()    # the hero combat
        self.gate = None    # the gate session
        self.machine = None    # the side story machine

    # The gate session, if any.
    def _gate_session(self):
        return self.gate

    # The stage machine, which is this made-up session itself, as it answers the calls.
    @property
    def stage_machine(self):
        return self

    # The side story machine.
    def _ss_machine(self):
        return self.machine


# The training room's behaviour.
class TrainingTest(unittest.TestCase):
    # Starts a training room on a fresh fight.
    def setUp(self):
        self.fight = FakeFight()
        self.training = fight_training.TrainingRoom(self.fight)

    # Only a stage marked as a training room is a training fight.
    def test_is_training(self):
        self.assertTrue(self.training._is_training_fight())
        self.fight.current_point_id = 31
        self.assertFalse(self.training._is_training_fight())
        self.fight.current_point_id = 404
        self.assertFalse(self.training._is_training_fight())

    # A fresh meter holds nothing and has not started.
    def test_new_meter(self):
        meter = self.training._train_new(True)
        self.assertEqual((meter["total"], meter["dirty"], meter["t0"], meter["by"], meter["elem"]), (0.0, True, None, {}, {}))
        self.assertFalse(self.training._train_new(False)["dirty"])

    # Damage is counted in total, by hero and by element, and starts the clock once; other stages count nothing.
    def test_add(self):
        with mock.patch("time.time", return_value=100.0):
            self.training._train_add(1, 40.0, element=3)
            self.training._train_add(99, 10.0)
        meter = self.fight._train
        self.assertEqual((meter["total"], meter["by"], meter["elem"], meter["dirty"], meter["t0"]), (50.0, {11: 40.0}, {3: 40.0}, True, 100.0))
        self.fight.current_point_id = 31
        self.training._train_add(1, 5.0)
        self.assertEqual(self.fight._train["total"], 50.0)

    # The meter is sent when it changed, at most each 0.4 seconds unless forced, with the totals and the damage per hero.
    def test_flush(self):
        with mock.patch("time.time", return_value=100.0):
            self.training._train_add(1, 40.0, element=3)
            self.training._train_add(99, 10.0)
        with mock.patch("time.time", return_value=101.0):
            self.training._train_flush()
        self.assertEqual(self.fight.first("gs2c_call_scene")["pack_args"], (50, 1000, 1, 11, 40, 3, 40))
        self.assertFalse(self.fight._train["dirty"])
        self.fight.events.clear()
        with mock.patch("time.time", return_value=101.1):
            self.training._train_flush()
        self.assertEqual(self.fight.sent(), [])
        self.fight._train["dirty"] = True
        with mock.patch("time.time", return_value=101.2):
            self.training._train_flush()
        self.assertEqual(self.fight.sent(), [])
        with mock.patch("time.time", return_value=101.2):
            self.training._train_flush(force=True)
        self.assertEqual(self.fight.sent(), ["gs2c_call_scene"])

    # Other stages never send the meter.
    def test_flush_elsewhere(self):
        self.fight.current_point_id = 31
        self.fight._train["dirty"] = True
        self.training._train_flush(force=True)
        self.assertEqual(self.fight.sent(), [])

    # A reset starts a fresh meter and shows it empty at once in a training room.
    def test_reset(self):
        self.fight._train["total"] = 5.0
        self.training._train_reset()
        self.assertEqual(self.fight._train["total"], 0.0)
        self.assertEqual(self.fight.sent(), ["gs2c_call_scene"])

    # The combo marker fills the combo meter, any other one casts the ultimate magic on the living heroes.
    def test_fill(self):
        self.training._train_fill("combo")
        self.fight.combat._rig_push_combo_energy.assert_called_once_with()
        self.fight._hero_uuid_to_buddy_id = {1: 11, 2: 12}
        self.fight._died_hero_uuids = {2}
        self.training._train_fill("ult")
        self.assertEqual([body["pack_args"] for kind, body in self.fight.events if kind == "gs2c_call_scene"], [(1, 1, 4032992, 1)])
        self.fight._revived_hero_uuids = {2}
        self.fight.events.clear()
        self.training._train_fill("ult")
        self.assertEqual(len(self.fight.events) - len(self.fight.lines()), 2)


# The achievement notes' behaviour.
class NotesTest(unittest.TestCase):
    # Starts notes on a fresh fight, with nothing counted yet.
    def setUp(self):
        BUMPED.clear()
        self.fight = FakeFight()
        self.notes = fight_notes.AchievementNotes(self.fight)

    # A room counts as its logic number in the chapter maps, and as the side story's room when there is one.
    def test_room_ids(self):
        self.assertEqual(self.notes._room_achievement_ids(), {40})
        self.fight.current_floor_id, self.fight.current_room_num = 7, 3
        self.assertEqual(self.notes._room_achievement_ids(), {50})
        self.fight.machine = types.SimpleNamespace(_cur=lambda: (1, {"room_id": 9}, "k"))
        self.assertEqual(self.notes._room_achievement_ids(), {50, 9})
        self.fight.machine = types.SimpleNamespace(_cur=lambda: (1, None, "k"))
        self.assertEqual(self.notes._room_achievement_ids(), {50})

    # Leaving a room unscathed counts it and reports progress; a hit, a death or no account counts nothing.
    def test_room_exit(self):
        self.fight.gate = types.SimpleNamespace(achievements=mock.Mock())
        self.notes._note_room_exit_achievements()
        self.assertEqual(BUMPED, [("unscathed_room_40", 1)])
        self.fight.gate.achievements.push_progress.assert_called_once_with({1087})
        BUMPED.clear()
        self.fight._damage_tally = {1: {1: 3.0}}
        self.notes._note_room_exit_achievements()
        self.fight._damage_tally = {}
        self.fight._died_hero_uuids = {1}
        self.notes._note_room_exit_achievements()
        self.fight._died_hero_uuids = set()
        self.fight.account_id = None
        self.notes._note_room_exit_achievements()
        self.assertEqual(BUMPED, [])

    # A room that ends an earlier finished node is a replay; the node being played does not count itself.
    def test_predecessor_replay(self):
        self.assertFalse(self.notes._is_predecessor_replay())
        self.fight.current_floor_id, self.fight.current_room_num, self.fight._ch3_node_id = 7, 3, 7
        self.assertTrue(self.notes._is_predecessor_replay())
        self.fight._ch3_node_id = 6
        self.assertFalse(self.notes._is_predecessor_replay())
        STORE.get_finished_node_ids.return_value = []
        self.fight._ch3_node_id = 7
        self.assertFalse(self.notes._is_predecessor_replay())
        STORE.get_finished_node_ids.return_value = [6]

    # A won, unscathed fight counts the unscathed enemies and rooms and the unhit magic, and the gate is told.
    def test_fight_end_won(self):
        self.fight.gate = types.SimpleNamespace(achievements=mock.Mock())
        self.notes._note_fight_end_achievements({"pack_args": [True]})
        self.assertEqual(BUMPED, [("unscathed_900", 1), ("unscathed_room_40", 1), ("unhit_900_5", 1)])
        self.fight.gate.achievements.push_progress.assert_called_once_with({1075, 1076, 1087, 1162})

    # A fight lost with a death counts the deaths only, and a hit magic is not counted as unhit.
    def test_fight_end_lost(self):
        self.fight._died_hero_uuids = {1}
        self.notes._note_fight_end_achievements({"pack_args": [False]})
        self.assertEqual(BUMPED, [("hero_deaths", 1)])
        BUMPED.clear()
        self.fight._died_hero_uuids = set()
        self.fight._hero_hit_magics = {5: 2}
        self.notes._note_fight_end_achievements({"pack_args": []})
        self.assertEqual(BUMPED, [("unscathed_900", 1), ("unscathed_room_40", 1)])

    # A failure while counting is logged and no account counts nothing.
    def test_fight_end_errors(self):
        self.notes._note_fight_end_achievements({"pack_args": 5})
        self.assertIn("achievement stats failed", self.fight.lines()[-1])
        BUMPED.clear()
        self.fight.account_id = None
        self.notes._note_fight_end_achievements({"pack_args": [True]})
        self.assertEqual(BUMPED, [])


if __name__ == "__main__":
    unittest.main()
