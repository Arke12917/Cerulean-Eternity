#!/usr/bin/env python3
# Fight server session: rooms, scene state, combat reports and room transitions.

from typing import Optional
import socket
import threading
import sys
import os
import argparse

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")

# The folder of the gate's modules, which the fight shares (the protocol, the key exchange and the outbox).
_GATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gate")
sys.path.insert(0, _GATE_DIR)

import skynet_crypt as crypt  # noqa: E402
from schema import build_sproto  # noqa: E402
import account_registry  # noqa: E402
import outbox  # noqa: E402
from core.router import Request, Router  # noqa: E402
from core.scene_router import SceneCall, SceneRouter  # noqa: E402
from features.fight_rooms.fight_stage_machine import StageMachine  # noqa: E402
from features.tome_of_fate.fight_curse_events import CurseEvents  # noqa: E402
from features.fight_connection.fight_gate_calls import GateCalls  # noqa: E402
from features.fight_connection.fight_login import FightLogin  # noqa: E402
from features.fight_connection.fight_wire import FightWire  # noqa: E402
from features.run_audit.fight_run_audit import RunAudit  # noqa: E402
from features.fight_rooms.fight_scene_ready import SceneReady  # noqa: E402
from features.fight_connection.fight_heartbeat import Heartbeat  # noqa: E402
from features.fight_connection.fight_acks import ClientMessages  # noqa: E402
from features.fight_rooms.fight_judge_tp import DoorCalls  # noqa: E402
from features.fight_rooms.fight_scene_doors import SceneActions  # noqa: E402
from features.room_scripts.fight_npc_calls import NpcCalls  # noqa: E402
from features.room_scripts.fight_saves import SceneSaves  # noqa: E402
from features.room_scripts.fight_scene_state import SceneState  # noqa: E402
from features.achievements.fight_notes import AchievementNotes  # noqa: E402
from features.boss_challenge.fight_training import TrainingRoom  # noqa: E402
from features.battle_team.fight_roster import TeamRoster  # noqa: E402
from features.battle_team.fight_combat import HeroCombat  # noqa: E402
from features.room_scripts.fight_scene_sync import SceneSync  # noqa: E402
from features.fight_rooms.fight_transitions import RoomTransitions  # noqa: E402
from features.chapter_nodes.fight_exits import NodeExits  # noqa: E402
from features.battle_tasks.fight_tasks import BattleTaskFight  # noqa: E402
from features.tome_of_fate.fight_run import TomeFight  # noqa: E402


# One client connection to the fight server.
class Session(FightWire, outbox.Outbox):
    # `conn` is the client's socket, `addr` its address, `sp` and `host` the protocol and its encoder, `log` the log writer.
    # Makes the features that handle the fight, registers what each handles and declares the state they share.
    def __init__(self, conn, addr: tuple, sp, host, log) -> None:
        self.conn = conn    # the client's socket, which the receive loop reads and a reconnect may replace
        self.addr = addr    # the client's address, for the log lines
        self.sp = sp    # the protocol definitions that decode requests and encode answers
        self.host = host    # the message encoder that builds answers and reads the headers of requests
        self.log = log    # the server's log writer, passed in so that a test can catch the lines
        self.recv_buf = b""    # the bytes received that do not make a whole packet yet; empty at the start
        self._rec_init("fs")
        self.tome = TomeFight(self)    # the Tome of Fate run
        self.task_banner = BattleTaskFight(self)    # the battle task banner
        self.node_exits = NodeExits(self)    # the node exits
        self.transitions = RoomTransitions(self)    # the room transitions
        self.scene_sync = SceneSync(self)    # the scene sync
        self.combat = HeroCombat(self)    # the hero combat
        self.squad = TeamRoster(self)    # the squad
        self.training = TrainingRoom(self)    # the training room
        self.achievement_notes = AchievementNotes(self)    # the achievement notes
        self.scene_state = SceneState(self)    # the scene state
        self.scene_saves = SceneSaves(self)    # the scene saves
        self.npc_calls = NpcCalls(self)    # the NPC scene calls
        self.scene_actions = SceneActions(self)    # the door scene calls
        self.door_calls = DoorCalls(self)    # the door calls
        self.client_messages = ClientMessages(self)    # the client messages
        self.heartbeat = Heartbeat(self)    # the heartbeat
        self.scene_ready = SceneReady(self)    # the scene ready message
        self.run_audit = RunAudit(self)    # the run audit
        self.login = FightLogin(self)    # the login
        self.gate_calls = GateCalls(self)    # the calls from other sessions
        self.curse_events = CurseEvents(self)    # the curse ring events
        self.stage_machine = StageMachine(self)    # the stage machine
        self.router = Router()    # sends each message to the method that handles it
        self.scene_router = SceneRouter()    # sends each scene call to its handlers, in order
        self._register_messages()
        self._register_scene_calls()
        self._declare_connection()
        self._declare_player()
        self._declare_position()
        self._declare_run_start()
        self._declare_room_flow()
        self._declare_scene()
        self._declare_replay()
        self._declare_clocks()
        self._declare_heroes()
        self._declare_test_rig()

    # Declares the key the game and the server agree on: both ciphers start plain and the login fills them in.
    def _declare_connection(self) -> None:
        self.rc4_w = None    # encrypts what is sent to the game; None (plain) until the login agrees a key
        self.rc4_r = None    # decrypts what the game sends; None (plain) until the login agrees a key
        self.logged_in = False    # whether the login finished; False until it does, which the recovery code reads
        self.server_key = crypt.randomkey()    # the server's half of the key exchange, drawn at random for each connection

    # Declares who plays: the hero, the account and the team start empty and the login token fills them in.
    def _declare_player(self) -> None:
        self.hero_uuid = None    # the unit id of the hero the player controls, from the login token; None before the login
        self.account_id = None    # the account that plays, from the login token; None before the login
        self.fight_team = None    # the team the login token named, or None; set by the login, read by the roster
        self._pending_hazard_redirect_room_id = None    # the room a hazard redirect sends the scene to, from the token
        # The highest God skill level that the finished nodes of the account gave; 0 without any.
        self._known_god_skill_level = 0
        # The hero the player controls now, which a switch changes; None means the first hero.
        self._active_hero_uuid = None

    # Declares where the fight is: the floor, the room, the stage and the node of the run, which the token and the rooms fill in.
    def _declare_position(self) -> None:
        self.current_room_num = None    # the room number on that floor; None until known
        # The floor (scene map) the player is on; None until the token or the first room says.
        self.current_floor_id = None
        self.current_point_id = None    # the stage (tower point) played; None until the token says
        # The story stage that the gate started, which the team push reads; None outside story stages.
        self._story_point_id = None
        self._story_floor_num = None    # the floor number of that story stage, for the team push; None outside story stages
        # Whether the gate pushed the battle team already, so the fight does not push it again.
        self._team_pushed_by_gate = False
        self._ch1_node_id = None    # the chapter 1 node being played; None outside chapter 1
        self._ch2_node_id = None    # the chapter 2 node being played, from the token; None outside chapter 2
        self._ch3_node_id = None    # the chapter 3 node being played, from the token; None outside chapter 3
        # The node of a story chapter stage, from the token, which its machine needs; None for other stages.
        self._sc_node_id = None
        self.current_task_id = None    # the battle task the room shows now; None when there is none
        self.fight_end_seen = False    # whether the fight of the room ended; False until the room's fight end arrives
        # The (floor, room) that the run log last recorded, so a room is logged once; None before the first.
        self._last_audited_room = None

    # Declares how the run began, a fresh start or a Continue, and what that changes; the replay of the run log fills it in.
    def _declare_run_start(self) -> None:
        self._run_start_ci = None    # the place of the node the run started in, in the node order; None until the log says
        # Whether the player pressed Continue to resume the node, not Retry; False for a fresh start.
        self._run_is_genuine_continue = False
        # Whether the run log holds a real record that decides the state; False until the login checks.
        self._log_authoritative = False
        # Whether the node was entered just now with nothing logged after it; False until the replay says.
        self._fresh_node_entry = False
        self._fresh_entry_ts = 0.0    # when that fresh entry was found, for a short wait before the node exit; 0.0 for none
        # Whether this chapter 3 node walks a floor that earlier nodes also walked; False until the replay says.
        self._ch3_floor_cumulative = False
        # The chapter 3 node whose entry the shared floor was last walked from; None before the replay.
        self._ch3_fc_entry = None
        # The entry story that a resumed shared floor plays again; None when there is none.
        self._resume_entry_story_id = None
        # ((floor, room), room id) of the first room a chapter 3 node must not walk back into; None when it may.
        self._ch3_no_backward_tp = None
        # Whether a node Continue came in this fight: the first is only an arrival, and a node exit clears it.
        self._node_continue_seen = False
        # The nodes whose save was already pushed in this fight, so each is pushed once.
        self._node_save_pushed_this_session: set = set()

    # Declares what the rooms, doors and mazes hold and what waits for a story or a heartbeat, all idle at the start.
    # It is called from `__init__`, so every one of these exists before the first message of the connection.
    def _declare_room_flow(self) -> None:
        self._maze_explore_cnt = 0    # how many wrong doors the player took in the maze; 0 until the first
        # The enemies killed in the current room, counted for the room's wave tasks; 0 at the start of each room.
        self.wave_kill_count = 0
        # How many right doors in a row the maze room had, its progress; a wrong door resets it.
        self._maze_evacuate_cnt = 0
        # The maze that was finished and waits for its room to load; None when none does.
        self._pending_maze_completion = None
        self._maze_conceptual_room = None    # the room number that the maze counts the real room as; None outside a maze
        # The room a punished maze player returns to; None until a punishment door was taken.
        self._maze_punishment_return = None
        # The node that the last door settles, for the heartbeat to settle if the game does not; None when none.
        self._tp_settle_hint = None
        self._tp_points_created: set = set()    # the door points already created in this room, so each is created once
        self._tp_points_to_reveal: list = []    # the door points created but not shown yet, which the next heartbeat shows
        self._air_wave_groups_to_close: list = []    # the air wall groups that the next heartbeat closes
        # Whether a door change is under way (the side story machine sets it), which holds back the next door.
        self._tp_transition_in_flight = False
        # When that door change began, so a stuck one can be let go; None when none is.
        self._tp_transition_in_flight_since = None
        # How long a door change may last before it is let go; the game's change takes a few seconds.
        self.TP_INFLIGHT_TIMEOUT_SECONDS = 15.0
        self._unlocked_boxes: set = set()    # the chest ids that were unlocked in this fight
        self._pending_node_exit = None    # the node exit that waits for a story to end, or None
        # When that node exit began to wait, so its wait has a limit; None when none waits.
        self._pending_node_exit_defer_started = None
        self._story_active = False    # whether a story is playing, which holds back node exits; False at the start
        # The longest a node exit or shared room waits for a story to end; three minutes covers the longest.
        self.NODE_EXIT_STORY_MAX_WAIT_SECONDS = 180.0
        # The chapter 3 shared room that waits for a story to end before it is passed; None when none.
        self._pending_ch3_shared_boundary_room = None
        self._pending_ch3_shared_boundary_defer_started = None    # when that room began to wait; None when none does
        self.battle_task_pending = False    # whether the battle task push waits for guides to finish
        self.battle_task_pending_since = None    # when it began to wait, so the wait has a limit; None when it does not
        self._battle_task_pending_guide_ids: set = set()    # the guides the battle task push waits for
        # The longest the battle task push waits for guides; twelve seconds is longer than a short guide.
        self.BATTLE_TASK_DEFER_SECONDS = 12.0
        self._appoint_char_done = False    # whether the appointed hero was already set in this fight; False at the start
        # The companion rejoin that waits for the game's removal report; None when none waits.
        self._appoint_rejoin_wait = None
        # How many heartbeats are left before the reversible timelines are synced; 0 when none.
        self._reversible_tl_pending = 0
        self._net_flip_at_hb = 0    # how many heartbeats are left before the net flips are synced; 0 when none
        self._rerun_fm_at_hb = 0    # how many heartbeats are left before the function modules run again; 0 when none
        # Whether the timelines that play after a function module wait to be synced.
        self._reversible_tl_post_pending = False
        self._resume_chain_ready_at = None    # when the resumed trigger chain may continue; None when it does not wait

    # Declares what the scene holds: variables, objects, doors, NPCs and the rooms cleared, all empty at the start.
    def _declare_scene(self) -> None:
        self.tower_sync_vars: dict = {}    # the variables of the whole tower that the scene scripts read and set
        self.room_sync_vars: dict = {}    # the variables of each room, by (floor, room)
        self._forever_vars: dict = {}    # the room variables that last for good, by (floor, room)
        self._scene_obj_visible: dict = {}    # the scene objects shown or hidden, by (floor, room) and object path
        self._appoint_tp_dirs_opened: dict = {}    # the doors that room scripts opened, by (floor, room): direction to door name
        # The (floor, room) pairs cleared; from the saved ones at the login unless the run log decides.
        self._cleared_rooms: set = set()
        self._interacted_npc_ids: set = set()    # the NPCs that were talked to, which the room scripts count
        self._room_func_npcs: dict = {}    # the functional NPCs spawned in each room, by (floor, room)
        self._func_npc_drop_uuids: dict = {}    # the dropped items of the functional NPCs that were not picked up yet, by NPC
        self._server_save_npc: dict = {}    # the NPCs whose data the server saved, by (floor, room) and NPC name
        self._exhibition_npc_event_names: dict = {}    # the room event that each exhibition NPC runs, by NPC id
        self._exhibition_npc_oneshot: set = set()    # the exhibition NPCs that run their event only once
        self._exhibition_npc_removed: set = set()    # the exhibition NPCs that were removed from the scene
        self._exhibition_npc_fired: set = set()    # the exhibition NPCs whose one-shot event already ran
        # Whether the God unit is in the scene, which its skills need; False until it is created.
        self._god_npc_synced = False
        # The scenes whose start position was moved already, so it is done once.
        self._born_pos_override_applied_slids: set = set()
        self._scene_enemy_ids: set = set()    # the enemy resource ids the game created in this scene, for the unscathed achievements
        self._friendly_npcs: dict = {}    # the friendly units by uuid as (resource id, camp, name), added when the game creates them
        self._npc_info: dict = {}    # the NPCs the game created, by uuid: (resource id, kind, camp)
        # The (scene, event) pairs that fired in this fight, so a resumed run plays each once.
        self._session_fired_ev: set = set()
        self._wave_fm_recorded: set = set()    # the (scene, event name) pairs of wave-clear module events logged, once each

    # Declares what a resume replays from the run log, which the scene reads when it starts; all empty until the replay ran.
    def _declare_replay(self) -> None:
        self._replay_removed_areas: dict = {}    # the areas removed in each room, which are removed again
        self._replay_wave_kills: dict = {}    # the waves killed in each room
        self._replay_story_records: dict = {}    # the stories recorded, by room id
        self._replay_obstacles: dict = {}    # the obstacles switched on or off in each room
        self._replay_plats: dict = {}    # the platforms moved in each room
        self._replay_effect_hidden: dict = {}    # the effects hidden in each room
        self._replay_server_save_npc: dict = {}    # the NPCs the server saved in each room
        self._replay_reversible_tl: dict = {}    # the reversible timelines to play again, by room
        self._replay_reversible_tl_post: dict = {}    # the reversible timelines that played after a function module, by room
        self._replay_net_flips: list = []    # the reversible timelines that were played an odd number of times
        self._replay_rerun_func_modules: list = []    # the function modules to run again

    # Declares the clocks that time a stage, one per kind of stage, which the scene ready message starts.
    def _declare_clocks(self) -> None:
        self._ex_fight_start_time = None    # when the EX stage began, for its clear time
        self._boss_fight_start_time = None    # when the boss stage began, for its clear time
        # The clear time that the game's HUD reported when it stopped the clock; None when it did not.
        self._hud_stop_use_time = None
        self._version_episode_fight_start_time = None    # when the version event stage began
        self._linear_fight_start_time = None    # when the Head Librarian stage began
        self._linear_blow_count = 0    # the finishing blows counted in the Head Librarian stage
        self._linear_magic_hist: dict = {}    # how many times each magic hit in the Head Librarian stage
        self._linear_condition_progress: dict = {}    # the progress of each Head Librarian condition
        self._weekly_fight_start_time = None    # when the weekly stage began
        self._weekly_wave_start = None    # when the current wave of the weekly stage began
        self._weekly_ct_start = None    # when the current combine timer of the weekly stage began
        self._weekly_pause_total = 0.0    # how long the weekly stage was paused in all, in seconds
        self._weekly_pause_since = None    # when the current pause began; None when it is not paused
        self._weekly_last_kill = None    # when the last enemy of the weekly stage was killed
        self._weekly_hp_max: dict = {}    # the full hit points of each unit of the weekly stage
        self._indep_fight_start_time = None    # when the independent stage began
        self._indep_paused_at = None    # when the independent stage was paused; None when it is not
        self._trial_fight_start_time = None    # when the Trial of Prophecy stage began
        self._trial_wave_start = None    # when the current wave of the Trial of Prophecy stage began
        self._material_fight_start_time = None    # when the material stage began
        self._buddy_tryout_fight_start_time = None    # when the character trial stage began
        self._infinite_fight_start_time = None    # when the current Brute Force floor began
        self._infinite_run_start_time = None    # when the Brute Force run began
        # The seconds of the earlier floors of the Brute Force run, from the token; 0 at the first floor.
        self._infinite_time_base = 0
        self._infinite_run_settled = False    # whether the Brute Force run was settled already, so it is settled once
        self._infinite_floor_idx = 1    # the Brute Force floor played, from the token; the first floor when it is not given
        # The character tutorial floor played, from the token; the first floor when it is not given.
        self._buddy_teach_floor_idx = 1

    # Declares the heroes and their fight: hit points, energy, damage, deaths and revives, all empty until the team is created.
    def _declare_heroes(self) -> None:
        self._hero_hp: dict = {}    # the hit points of each unit, by uuid, as the game last reported them
        self._energy_ult: dict = {}    # the ultimate energy of each hero, by uuid
        self._energy_ult_max: dict = {}    # the most ultimate energy of each hero
        self._energy_extra: dict = {}    # (gain, spend) rates of each hero's energy, from its attributes
        self._attr_seen: set = set()    # the units whose attributes were seen already, so they are read once
        # Whether the game's attribute reports are ignored; restoring a Tome of Fate run sets it.
        self._attr_sync_locked = False
        self._damage_tally: dict = {}    # the damage each unit dealt and took, by uuid and kind
        self._last_damager: dict = {}    # the unit that last hit each unit, by uuid
        self._hero_hit_magics: dict = {}    # how many times each magic of the heroes hit
        self._magic_damage_count = 0    # how many hits of heroes' magics were counted; 0 at the start
        self._hero_uuid_to_buddy_id: dict = {}    # the squad's heroes: unit uuid to character id; empty until the team is created
        self._died_hero_uuids: set = set()    # the heroes that died
        self._revived_hero_uuids: set = set()    # the heroes that were revived after dying
        self._revive_cnt = 0    # how many revives were used, which the revive price counts; 0 at the start
        self._left_slots: dict = {}    # the squad slots whose hero left the field, by slot
        self._ch3_sub_hero_joined: set = set()    # the slots where the chapter 3 support hero joined
        # The training room's tally of damage and fights, made by the training feature.
        self._train = self.training._train_new(False)

    # Declares the state of the test rig, which tests set to try one thing in a stage; idle without a rig.
    def _declare_test_rig(self) -> None:
        self._rig_combo_pushed = False    # whether the rig's combo energy was pushed
        # The fragment (id, level, path) that the rig gives when the scene is ready; None when none.
        self._rig_pending_fragment_level = None
        self._rig_combo_due_at = None    # when the rig's combo energy is due; None when it is not

    # The base magics of the test rig's combo meter: (amount from which one applies, magic id, level), the biggest first.
    _COMBO_BASES = ((1000, 403210032, 1), (850, 199916908, 1), (400, 403210031, 1), (0, 199916907, 1))
    # The step magics that add the rest of a combo amount to the meter: (amount each adds, magic id), the biggest first.
    _COMBO_STEPS = ((40, 102102702), (10, 1027428), (5, 1027427), (1, 1027416))
    # The magic that gives a hero's ultimate energy back to the game after a Tome of Fate run is restored.
    _ULT_REFRESH_MAGIC = 1013691
    # The number of the magic action report that says a magic started, as the game numbers its reports.
    _MAGIC_ACTION_START = 1
    # The number of the magic action report that says a magic ended.
    _MAGIC_ACTION_START_END = 2
    # The number of the magic action report that sets the status of a unit.
    _MAGIC_ACTION_SET_NPC_STATUS = 25
    # The status number of a dead unit, as the game numbers the states.
    _CHAR_STATE_DIE = 5
    # The magics that stand for a Light Dust gain in the Tome of Fate: magic id to the amount gained.
    _LIGHT_DUST_MARKER_MAGICS = {61712371: 2, 61708371: 5, 61708372: 10, 61708373: 50}
    # The ability phrase that raises Light Dust gains.
    _LIGHT_DUST_GAIN_PHRASE = 50018
    # What a Light Dust gain is multiplied by when the run owns the gain phrase.
    _LIGHT_DUST_GAIN_FACTOR = 1.5
    # The scene variable that marks a respawned dummy in the training room.
    _TRAIN_RESET_VAR = "training_reset"
    # The scene variable that asks the training room to fill the combo meter.
    _TRAIN_FILL_COMBO_VAR = "training_fill_combo"
    # The scene variable that asks the training room to fill the ultimates.
    _TRAIN_FILL_ULT_VAR = "training_fill_ult"
    # The magic cast on each hero to fill its ultimate in the training room.
    _TRAIN_FILL_ULT_MAGIC = 4032992
    # The chest status that lets the player open the chest, as the scene numbers it.
    BATTLE_EPISODE_BOX_STATE_OPEN_INTERACTIVE = 2
    # The chest status of a chest that was opened already.
    BATTLE_EPISODE_BOX_STATE_ALREADY_INTERACTIVE = 3

    # The gate session of the same account, or None when nobody is logged in or the gate session is gone.
    def _gate_session(self):
        if not self.account_id:
            return None
        account_state = account_registry.REGISTRY.get(self.account_id)
        return account_state.gate_session if account_state else None

    # Gives a message to the method registered for it. Anything else is logged and, if it expects an answer, acknowledged.
    def handle_generic(self, proto_name: str, proto_id: int, session_id: Optional[int], body: dict) -> None:
        if self.router.dispatch(Request(proto_name, session_id, proto_id, body)):
            return

        self.log(f"[fs] UNHANDLED proto {proto_name} (id={proto_id}) "
                 f"session={session_id} body={body}")
        if session_id is not None and proto_name in self.sp.proto_by_name:
            _, _, resp_type = self.sp.proto_by_name[proto_name]
            if resp_type is not None:
                try:
                    self.send_reply(proto_name, session_id, {"errcode": 0}, proto_id)
                except Exception as e:
                    self.log(f"[fs] couldn't auto-ack {proto_name}: {e}")

    # Registers every message handler.
    def _register_messages(self) -> None:
        self.scene_ready.register(self.router)
        self.heartbeat.register(self.router)
        self.client_messages.register(self.router)
        self.door_calls.register(self.router)
        self.npc_calls.register(self.router)
        self.scene_state.register(self.router)
        self.combat.register(self.router)
        self.transitions.register(self.router)
        self.task_banner.register(self.router)
        self.tome.register(self.router)
        self.router.add("c2gs_call_scene", self._on_call_scene)
        self.router.add("c2gs_reconnect_fs", self._on_reconnect_fs)
        self.router.add("c2gs_recover_fs_done", self._on_recover_fs_done)

    # Registers every scene call handler, in the order the old code tried them.
    def _register_scene_calls(self) -> None:
        self.scene_router.add(("coop_pos", "coop_ready", "coop_npc_new", "coop_npc_pos", "coop_anim", "coop_cutin", "coop_npc_hp", "coop_hit", "coop_act", "coop_died", "coop_hold", "coop_loaded", "coop_wave", "coop_wave_failed", "coop_foe"), self.scene_saves._scene_coop_pos_etc)
        self.scene_router.add("fight_end", self.scene_saves._scene_fight_end)
        self.scene_router.add(None, self.scene_saves._scene_log_call)
        self.scene_router.add(None, self.scene_saves._scene_any)
        self.scene_router.add("check_attrs", self.scene_saves._scene_check_attrs)
        self.scene_router.add("check_attrs", self.scene_saves._scene_check_attrs_2)
        self.scene_router.add("stop_fight_time", self.scene_saves._scene_stop_fight_time)
        self.scene_router.add("stop_fight_time", self.scene_saves._scene_stop_fight_time_2)
        self.scene_router.add("start_fight_time", self.scene_saves._scene_start_fight_time)
        self.scene_router.add(None, self.scene_saves._scene_any_2)
        self.scene_router.add("open_all_transmit", self.scene_actions._scene_open_all_transmit)
        self.scene_router.add("open_all_transmit", self.scene_actions._scene_open_all_transmit_2)
        self.scene_router.add("report_player_blow_cnt", self.scene_saves._scene_report_player_blow_cnt)
        self.scene_router.add("set_npc_status", self.npc_calls._scene_set_npc_status)
        self.scene_router.add(("on_timeline_start", "on_timeline_end", "on_story_begin", "on_story_end"), self.scene_saves._scene_on_timeline_start_etc)
        self.scene_router.add("on_reversible_timeline_end", self.scene_saves._scene_on_reversible_timeline_end)
        self.scene_router.add("wave_monster_all_killed", self.scene_actions._scene_wave_monster_all_killed)
        self.scene_router.add(("set_custom_variable", "set_forever_variable"), self.scene_saves._scene_set_custom_variable_etc)
        self.scene_router.add("training_anomaly_damage", self.scene_actions._scene_training_anomaly_damage)
        self.scene_router.add("set_sync_save_var", self.scene_saves._scene_set_sync_save_var)
        self.scene_router.add("set_route_status", self.scene_saves._scene_set_route_status)
        self.scene_router.add("auto_save_scene_data", self.scene_saves._scene_auto_save_scene_data)
        self.scene_router.add("actvie_obstacle", self.scene_saves._scene_actvie_obstacle)
        self.scene_router.add("creat_scene_npc", self.npc_calls._scene_creat_scene_npc)
        self.scene_router.add("add_server_save_npc", self.npc_calls._scene_add_server_save_npc)
        self.scene_router.add("set_cd_npc_can_hit", self.npc_calls._scene_set_cd_npc_can_hit)
        self.scene_router.add("hero_go_out", self.scene_actions._scene_hero_go_out)
        self.scene_router.add("change_appoint_char", self.scene_actions._scene_change_appoint_char)
        self.scene_router.add("open_appoint_tp_dir", self.scene_actions._scene_open_appoint_tp_dir)
        self.scene_router.add("save_scene_data", self.scene_saves._scene_save_scene_data)
        self.scene_router.add("report_position", self.scene_saves._scene_report_position)
        self.scene_router.add("save_sceneobj_visible", self.scene_saves._scene_save_sceneobj_visible)
        self.scene_router.add("judge_tp", self.door_calls._scene_judge_tp)
        self.scene_router.add("fight_end", self.door_calls._scene_fight_end_2)
        self.scene_router.add("fight_end", self.door_calls._scene_fight_end_3)
        self.scene_router.add("fight_end", self.door_calls._scene_fight_end_4)
        self.scene_router.add("fight_end", self.door_calls._scene_fight_end_5)
        self.scene_router.add("fight_end", self.door_calls._scene_fight_end_6)
        self.scene_router.add("fight_end", self.door_calls._scene_fight_end_7)
        self.scene_router.add("enable_god_skill", self.scene_actions._scene_enable_god_skill)
        self.scene_router.add("set_god_skill_level", self.scene_actions._scene_set_god_skill_level)
        self.scene_router.add("add_functional_npc_new", self.npc_calls._scene_add_functional_npc_new)
        self.scene_router.add("add_functional_npc", self.npc_calls._scene_add_functional_npc)
        self.scene_router.add("complete_task", self.scene_actions._scene_complete_task)
        self.scene_router.add("remove_exhibition_npc", self.npc_calls._scene_remove_exhibition_npc)
        self.scene_router.add("add_exhibition_functional_npc", self.npc_calls._scene_add_exhibition_functional_npc)
        self.scene_router.add("add_battle_episode_box", self.scene_actions._scene_add_battle_episode_box)
        self.scene_router.add("change_battle_episode_box_status", self.scene_actions._scene_change_battle_episode_box_status)
        self.scene_router.add("chapter_node_continue", self.scene_actions._scene_chapter_node_continue)

    # Handles the game's c2gs_call_scene message: runs the scene call handlers for its method in order.
    def _on_call_scene(self, request: Request) -> None:
        body = request.body
        method = body.get("method") if body else None
        self.scene_router.run(SceneCall(method, request))

    # Handles the game's c2gs_reconnect_fs message.
    def _on_reconnect_fs(self, request: Request):
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        return self._rec_handle_reconnect(proto_name, proto_id, session_id, body)

    # Handles the game's c2gs_recover_fs_done message.
    def _on_recover_fs_done(self, request: Request):
        body = request.body
        return self._rec_on_recover_done(body)









# Starts the fight server: listens on the port and gives each connection to a new session on its own thread.
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8889,
                    help="fight-server port; the gate's enter_room (203) "
                         "response must advertise fs_addr=<host-ip>:<this port>")
    args = ap.parse_args()

    sp, host = build_sproto()

    # Writes one line of the server log and flushes it at once, so the line is not held back in a buffer.
    def log(msg) -> None:
        sys.stdout.write(msg + "\n")
        sys.stdout.flush()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((args.host, args.port))
    srv.listen(16)
    log(f"[fs] listening on {args.host}:{args.port}  (raw TCP, fight server; RC4 counters 4-7)")

    srv.settimeout(1.0)
    while True:
        try:
            conn, addr = srv.accept()
        except socket.timeout:
            continue
        except KeyboardInterrupt:
            log("[fs] shutting down (Ctrl+C)")
            break
        s = Session(conn, addr, sp, host, log)
        threading.Thread(target=s.run, daemon=True).start()


if __name__ == "__main__":
    main()
