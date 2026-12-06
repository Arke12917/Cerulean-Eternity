# Tests of the small client messages of a fight (features/fight_connection/fight_acks and the parts it inherits).

import sys
import types
import unittest
from unittest import mock

import support

# The made-up storage, which records what is saved.
STORE = mock.Mock()
# The made-up co-op lobby, which records what is relayed.
COOP = mock.Mock()
# What the real modules are replaced with.
STUBS = {"state_store": STORE}
# The modules of the three classes, which are forgotten around the import.
MODULES = ["features.fight_connection.fight_acks", "features.battle_team.fight_switch_hero", "features.fight_connection.fight_leave"]
support.forget(*MODULES, *STUBS)
with mock.patch("builtins.print"):
    # The co-op modules are imported at the top of the code under test, so they are stubbed for the import too.
    fight_acks = support.import_with("features.fight_connection.fight_acks", {**STUBS, **support.coop_stubs(COOP)})
support.forget(*MODULES)


# A made-up fight session holding the hero, the stage and the features the messages reach.
class FakeFight(support.RecordingPlayer):
    # Starts in stage 5 with the hero 1 controlled and no goal progress.
    def __init__(self):
        super().__init__("a")
        self.current_point_id = 5    # the stage
        self._active_hero_uuid = 1    # the controlled hero
        self._hero_uuid_to_buddy_id = {2: 20}    # the heroes by uuid
        self._linear_condition_progress = {}    # the stage goals' counts
        self.replies = []    # the answers sent
        self.gate = None    # the gate session
        self.audit_scope = None    # whether the run is audited
        self.audited = []    # the audit events
        self.tome = types.SimpleNamespace(_equation_magic_applied=False, _sync_equation_magics=mock.Mock(),
                                          _curse_run_resumable=lambda: False)    # the Tome state
        self.scene_sync = mock.Mock()    # the scene sync
        self.scene_state = mock.Mock()    # the scene state
        self.scene_state._infinite_run_resumable.return_value = False

    # The gate session, if any.
    def _gate_session(self):
        return self.gate

    # The run audit, which is this made-up session itself, as it records the audit calls.
    @property
    def run_audit(self):
        return self

    # The scope of the run's audit log, if any.
    def _audit_scope(self):
        return self.audit_scope

    # Records an answer.
    def send_reply(self, name, session_id, body, proto_id):
        self.replies.append((name, session_id, body, proto_id))

    # Records an audit event.
    def _audit(self, kind, data=None):
        self.audited.append((kind, data))


# A made-up request as the router hands it over.
def request(name="c2gs_x", **body):
    return types.SimpleNamespace(name=name, proto_id=7, session_id=5, body=body)


# The behaviour of the client messages.
class ClientMessagesTest(unittest.TestCase):
    # Starts the messages on a fresh fight, with the co-op lobby made up.
    def setUp(self):
        STORE.reset_mock()
        COOP.reset_mock()
        patch = mock.patch.dict(sys.modules, support.coop_stubs(COOP))    # the leave code imports the co-op modules when it runs
        patch.start()
        self.addCleanup(patch.stop)
        self.fight = FakeFight()
        self.messages = fight_acks.ClientMessages(self.fight)

    # Module ready and slated settlement are only answered.
    def test_plain_acks(self):
        self.messages._on_module_ready(request())
        self.messages._on_slated_settlement(request())
        self.assertEqual([reply[:3] for reply in self.fight.replies],
                         [("c2gs_module_ready", 5, {"errcode": 0}), ("c2gs_slated_settlement", 5, {"errcode": 0})])

    # A cast or stop is traced and relayed to the co-op lobby, a missile report is only traced, and each is answered.
    def test_cast_skill(self):
        self.messages._on_cast_skill(request("c2gs_cast_skill", id=1))
        COOP.trace.assert_called_once()
        COOP.relay_cast.assert_called_once_with(self.fight, {"id": 1})
        self.messages._on_cast_skill(request("c2gs_stop_skill"))
        COOP.relay_stop.assert_called_once()
        self.messages._on_cast_skill(request("c2gs_cast_missile"))
        COOP.trace_missile.assert_called_once()
        self.assertEqual(len(self.fight.replies), 3)

    # A story record is saved for the room and audited; one without a room is only answered.
    def test_story_record(self):
        self.messages._on_add_story_record(request("c2gs_add_story_record", story_id=3, room_id=4))
        STORE.mark_story_record.assert_called_once_with("a", 4, 3)
        self.assertEqual(self.fight.audited, [("story_record", {"room_id": 4, "story_id": 3})])
        self.assertEqual(self.fight.replies[0][2], {"errcode": 0, "story_id": 3, "room_id": 4})
        self.messages._on_add_story_record(request("c2gs_add_story_record", story_id=3))
        STORE.mark_story_record.assert_called_once()

    # Goal progress adds up by goal and is answered; a report without a goal changes nothing.
    def test_condition_value(self):
        self.messages._on_client_behavior_add_condtion_value(request(id=9, value=2))
        self.messages._on_client_behavior_add_condtion_value(request(id=9))
        self.messages._on_client_behavior_add_condtion_value(request(value=4))
        self.assertEqual(self.fight._linear_condition_progress, {9: 3})
        self.assertEqual(len(self.fight.replies), 3)

    # Switching to a hero makes it the controlled one, relays it and syncs the equation magic; a check only acknowledges.
    def test_switch_hero(self):
        self.messages._on_check_switch_hero(request("c2gs_check_switch_hero", uuid=2))
        self.assertEqual(self.fight._active_hero_uuid, 1)
        self.messages._on_check_switch_hero(request("c2gs_switch_hero", uuid=2))
        self.assertEqual(self.fight._active_hero_uuid, 2)
        COOP.relay_switch.assert_called_once_with(self.fight)
        self.fight.tome._sync_equation_magics.assert_not_called()
        self.fight.tome._equation_magic_applied = True
        self.messages._on_check_switch_hero(request("c2gs_switch_hero", uuid=2))
        self.fight.tome._sync_equation_magics.assert_called_once_with()
        self.assertEqual(len(self.fight.replies), 3)

    # Quitting the scene tells the co-op lobby, removes left units and keeps a resumable run, else drops the stage run.
    def test_quit_scene(self):
        self.fight.gate = mock.Mock()
        self.messages._on_quit_scene(request())
        COOP.on_fight_closed.assert_called_once_with(self.fight)
        self.fight.scene_sync._flush_leaked_npcs.assert_called_once_with("quit_scene")
        self.fight.gate.exits.drop_stage_run.assert_called_once_with()
        self.fight.tome._curse_run_resumable = lambda: True
        self.messages._on_quit_scene(request())
        self.fight.gate.tome_run.keep_on_quit.assert_called_once_with()
        self.fight.tome._curse_run_resumable = lambda: False
        self.fight.scene_state._infinite_run_resumable.return_value = True
        self.messages._on_quit_scene(request())
        self.fight.gate.brute_force.keep_on_quit.assert_called_once_with()

    # Quitting without a gate session, or from a fight without a stage, leaves the run alone and says so.
    def test_quit_scene_without_gate(self):
        self.messages._on_quit_scene(request())
        self.assertIn("active_run DROPPED", self.fight.lines()[-1])
        self.fight.current_point_id = None
        self.messages._on_quit_scene(request())
        self.assertEqual(len(self.fight.replies), 2)

    # Leaving the chapter clears the tower progress, then drops the resume pointer of an audited run, or the cleared rooms.
    def test_chapter_quit(self):
        self.fight.gate = mock.Mock()
        self.messages._on_chapter_quit(request(is_player_exit=True))
        self.fight.gate.progress.leave.assert_called_once_with()
        STORE.clear_cleared_rooms.assert_called_once_with("a")
        self.fight.audit_scope = "scope"
        self.messages._on_chapter_quit(request(is_player_exit=True))
        STORE.clear_active_run.assert_called_once_with("a")
        self.assertEqual(self.fight.replies[0][2], {"err_code": 0})


if __name__ == "__main__":
    unittest.main()
