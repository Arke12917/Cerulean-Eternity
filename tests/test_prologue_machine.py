# Tests of the prologue machine of a fight (features/stage_machines/prologue_machine), with a made-up two-floor prologue.

import types
import unittest
from unittest import mock

import support

# The made-up prologue stage: floor 1 on map 10 and floor 2 on map 20, each with the single room 1.
STAGE = {"tower_id": 1, "floors": [
    {"map_id": 10, "floor_idx": 1, "start_room_num": 1, "rooms": {
        "1": {"room_id": 11, "end_dir": 0, "fight_end_gated_dirs": [], "connections": {}}}},
    {"map_id": 20, "floor_idx": 2, "start_room_num": 1, "rooms": {
        "1": {"room_id": 21, "end_dir": 0, "fight_end_gated_dirs": [], "connections": {}}}}], "task_groups": {}}
# The made-up prologue data: its stage, a preset team per floor and a record of the floors reached.
PROLOGUE = support.stub("prologue", stage=lambda: STAGE, team=lambda floor_idx: {"buddys": [{"buddy_id": 100 + floor_idx}]},
                        mark_floor=mock.Mock())
# The made-up side-story data, which the side-story machine module needs to be imported.
SIDESTORY = support.stub("sidestory", STAGES={}, NO_BACKTRACK_STAGES=set(), HARD_STAGES=set(), MAZE_WAYPOINTS=(1, 2, 3, 4))
# The made-up compendium, which has no drops.
COMPENDIUM = support.stub("compendium", fixed_drop_item=lambda npc_id: None, collection_for_item=lambda item: None)
# The made-up packer, which hands its arguments back as they are.
SERI = support.stub("core.seri", pack=lambda *args: args, unpack=lambda value: value)
# The made-up chapter data, which has no floor of a chain.
STORYCHAP = support.stub("storychap", floor_is_chain=lambda floor: False)
# The made-up storage, which the prologue does not use.
STATE = support.stub("state_store")
# What the real modules are replaced with.
STUBS = {"features.new_player_intro.prologue": PROLOGUE, "features.story_data.sidestory": SIDESTORY, "features.archive.compendium": COMPENDIUM, "core.seri": SERI, "features.story_data.storychap": STORYCHAP, "state_store": STATE}
SIDE_MODULE = "features.stage_machines.side_story_machine"    # the module the prologue machine builds on
MODULE = "features.stage_machines.prologue_machine"    # the module under test
support.forget(MODULE, SIDE_MODULE)
with mock.patch("builtins.print"):
    prologue_machine = support.import_with(MODULE, STUBS)    # the module under test, with its names stubbed
support.forget(MODULE, SIDE_MODULE)


# A made-up fight session on floor 10, room 1, with the pieces the prologue machine uses.
class FakeSession(support.RecordingPlayer):
    # Starts on the first floor, logged in as "a".
    def __init__(self):
        super().__init__("a")
        self.current_floor_id = 10    # the floor the player is on
        self.current_room_num = 1    # the room the player is in
        self.fight_end_seen = False    # whether the room's fight ended
        self._tp_points_created = set()    # the doors made in the room
        self._tp_points_to_reveal = []    # the doors waiting to glow
        self.wave_kill_count = 0    # the waves killed in the room
        self._story_floor_num = None    # the floor of the story
        self.fight_team = None    # the preset team of the floor
        self._team_pushed_by_gate = True    # whether the gate already sent the team
        self.pushed = []    # what the squad was asked to do
        # The squad, which records that the team was made.
        self.squad = types.SimpleNamespace(_push_create_battle_team=lambda: self.pushed.append("team"))


# The tests of the prologue machine.
class PrologueMachineTest(unittest.TestCase):
    # Starts the machine on a fresh session.
    def setUp(self):
        PROLOGUE.mark_floor.reset_mock()
        self.session = FakeSession()
        self.machine = prologue_machine.PrologueMachine(self.session, 7)

    # The machine follows the prologue's own stage and logs as the prologue.
    def test_start_and_log(self):
        self.assertIs(self.machine.stage, STAGE)
        self.assertEqual(self.machine.epi, 7)
        self.machine.log("hello")
        self.assertEqual(self.session.lines(), ["[prologue] hello"])

    # The prologue makes no doors.
    def test_no_doors(self):
        self.assertIsNone(self.machine._open_exits(STAGE["floors"][0], STAGE["floors"][0]["rooms"]["1"], (10, 1)))

    # A door area is answered as handled and ignored, and anything else is not the machine's.
    def test_judge_tp(self):
        self.assertTrue(self.machine.on_judge_tp("tp2"))
        self.assertEqual(self.session.lines(), ["[prologue] judge_tp tp2: ignored (the client changes floors itself)"])
        self.assertFalse(self.machine.on_judge_tp("area"))
        self.assertFalse(self.machine.on_judge_tp(3))

    # A move to the next floor makes that floor's preset team and saves the floor.
    def test_next_floor(self):
        self.machine.on_tp_next_room({"floor_idx": 2, "room_num": 1})
        self.assertEqual((self.session.current_floor_id, self.session._story_floor_num), (20, 2))
        self.assertEqual(self.session.fight_team, {"buddys": [{"buddy_id": 102}]})
        self.assertFalse(self.session._team_pushed_by_gate)
        self.assertEqual(self.session.pushed, ["team"])
        PROLOGUE.mark_floor.assert_called_once_with("a", 2)
        self.assertEqual(self.session.lines()[-1], "[prologue] floor 2: preset team [102]")

    # A move within the floor changes nothing, and a floor of nobody's account is not saved.
    def test_same_floor_and_no_account(self):
        self.machine.on_tp_next_room({"floor_idx": 1, "room_num": 1})
        self.assertEqual(self.session.pushed, [])
        PROLOGUE.mark_floor.assert_not_called()
        self.session.account_id = ""
        self.machine.on_tp_next_room({"floor_idx": 2, "room_num": 1})
        self.assertEqual(self.session.pushed, ["team"])
        PROLOGUE.mark_floor.assert_not_called()

    # A won fight clears the room and is answered as won.
    def test_fight_end_won(self):
        self.machine.on_fight_end({"pack_args": [True]})
        self.assertEqual((self.machine.cleared, self.session.fight_end_seen), ({(10, 1)}, True))
        self.assertEqual(self.session.first("gs2c_fight_end"), {"is_win": True})
        self.assertEqual(self.session.lines()[-1], "[prologue] floor 1 fight_end: cleared")

    # A lost fight is answered as lost and clears nothing.
    def test_fight_end_lost(self):
        self.machine.on_fight_end({"pack_args": [False]})
        self.assertEqual((self.machine.cleared, self.session.fight_end_seen), (set(), False))
        self.assertEqual(self.session.first("gs2c_fight_end"), {"is_win": False})
        self.assertEqual(self.session.lines()[-1], "[prologue] floor 1 fight_end: LOST")

    # A fight on a floor the prologue lacks shows a question mark for the floor.
    def test_floor_number(self):
        self.session.current_floor_id = 99
        self.assertEqual(self.machine._floor_number(), "?")
        self.session.current_floor_id = 20
        self.assertEqual(self.machine._floor_number(), 2)


if __name__ == "__main__":
    unittest.main()
