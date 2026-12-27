# The scene ready message of a fight: the game loaded a room's scene and the server fills it.

import time

from features.story_data import routes as stage_routes
from features.story_mazes import data as maze_tables
from features.fight_rooms import data as fight_rooms
from features.battle_tasks import data as task_data
from features.room_scripts import data as script_settings
from features.room_scripts import index as room_index
import test_rig
import state_store
from core import seri
from features.story_data import sidestory
from features.stellar_resonance import data as stellar_data
from features.tome_of_fate import data as tome_data
from features.material_stages import data as material_data
from features.head_librarian import data as librarian_data
from features.brute_force import data as brute_data
from features.boss_challenge import data as boss_data
from features.character_tutorial import data as tutorial_data
from core.router import Request
from core.router import Router

# The God unit of an Infinite Multiverse stage: the game's own tower table leaves it empty for the Core Area towers, so the game
# would add no God unit and the combo meter would never exist. It is the unit most towers (and the Peripheral Area) use.
WEEKLY_GOD_CHAR = 3001000


# The scene ready behaviour of one fight connection.
class SceneReady:
    # `fight` is the fight session whose scene ready message this is.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to
        self._reversible_tl_repushes = 4    # how many heartbeats a resumed run's reversible timelines are sent again, so the scene has time to load them
        self._proactive_room_open_pushed: set = set()    # the shared chapter 1 rooms whose opening was pushed already, so each is pushed once; none at the start

    # Tells `router` which messages this feature answers.
    def register(self, router: Router) -> None:
        router.add("c2gs_scene_ready", self._on_scene_ready)

    # Answers the game's report that the scene of a room is loaded: gives the scene everything the room needs, in order.
    # The room's saved state, doors, chests and NPCs are sent, the clocks of the stage's mode start and the game is answered.
    def _on_scene_ready(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        self._ready_room_state()
        self._ready_scene_setup()
        self._fight.scene_sync._push_sync_server_save_npc()
        self._ready_answer(proto_id, session_id)
        self._ready_after_answer()
        self._ready_stage_modes()
        self._ready_room_contents()

    # Brings the server's picture of the room up to date before the scene is set up: co-op, flags, replays, nodes and the maze.
    def _ready_room_state(self) -> None:
        self._ready_coop()
        self._ready_reset_flags()
        self._ready_replayed_room()
        self._ready_advance_nodes()
        self._ready_open_cleared_room()
        self._fight.scene_state._maybe_queue_air_wave_group_close(
            self._fight.current_floor_id, self._fight.current_room_num, "re-entered live")
        self._ready_leave_maze()

    # Sets the scene up: its entry condition, test casts, God unit, saved variables and position, sub hero, doors and timelines.
    def _ready_scene_setup(self) -> None:
        self._ready_enter_condition()
        self._ready_test_rig_casts()
        self._ready_god_unit()
        self._ready_rig_combo_timer()
        self._ready_continue_vars()
        self._ready_continue_position()
        self._ready_hazard_redirect()
        self._ready_sub_hero()
        self._ready_sync_saved_state()
        self._ready_reopen_doors()
        self._ready_sync_scene_objects()
        self._ready_replay_timelines()

    # What follows the answer: the battle task, the entry story, the settle pushes of chapters 1 and 2 and the audit row.
    def _ready_after_answer(self) -> None:
        self._ready_battle_task()
        if self._fight._resume_entry_story_id:
            self._fight.scene_sync._push_node_entry_story()
        self._ready_flush_settle_ch1()
        self._ready_flush_settle_ch2()
        self._ready_audit_room()

    # Starts what the stage's mode needs, one step for each mode, and resets the tallies of the fight.
    def _ready_stage_modes(self) -> None:
        self._ready_ex()
        self._ready_material()
        self._ready_brute_force()
        self._ready_buddy_teach()
        self._ready_boss()
        self._ready_stellar()
        self._ready_tome()
        self._ready_buddy_tryout()
        self._ready_librarian()
        self._ready_independent()
        self._ready_trial()
        self._ready_weekly()
        self._ready_reset_tallies()

    # Fills the room: the battle skill, buffs, chests, NPCs, maze state, the passed state, the God skill and the doors.
    def _ready_room_contents(self) -> None:
        self._fight.squad._push_battle_skill()
        self._ready_infinite_buffs()
        self._ready_minesweeper_buffs()
        self._ready_room_chests()
        self._ready_restore_npcs()
        self._ready_maze_completion()
        if self._fight.fight_end_seen and (
                self._fight.current_floor_id, self._fight.current_room_num) in maze_tables.ADDED_ROOMS:
            self._fight.transitions._push_maze_room_open(self._fight.current_floor_id, self._fight.current_room_num)
        elif self._fight.fight_end_seen:
            self._fight.transitions._push_room_pass_status(1)
        self._ready_god_skill()
        self._fight.transitions._push_create_room_tp_points()
        self._ready_maze_progress()

    # Tells the co-op lobby that the scene is ready.
    def _ready_coop(self) -> None:
        try:
            from features.coop import war as coop_war
            coop_war.on_scene_ready(self._fight)
        except Exception as e:
            self._fight.log(f"[coop] on_scene_ready failed: {e}")

    # Clears what belonged to the scene that was left: the door transition guard, the companion pick and the attribute reports.
    def _ready_reset_flags(self) -> None:
        self._fight._tp_transition_in_flight = False
        self._fight._tp_transition_in_flight_since = None
        self._fight._appoint_char_done = False
        self._fight._attr_seen = set()
        self._fight._attr_sync_locked = False

    # A replayed maze room forgets the doors it created, so they are created again.
    def _ready_replayed_room(self) -> None:
        if (self._fight.current_floor_id, self._fight.current_room_num) in maze_tables.REPLAYED_ROOMS:
            self._fight._tp_points_created = set()
            self._fight._tp_points_to_reveal = []

    # Moves the chapter 1, 2 and 3 runs on to the node that this room belongs to.
    def _ready_advance_nodes(self) -> None:
        try:
            self._fight.node_exits._maybe_advance_node("ch1")
        except Exception as e:
            self._fight.log(f"[fs] _maybe_advance_node(ch1) failed: {e}")
        try:
            self._fight.node_exits._maybe_advance_node("ch2")
        except Exception as e:
            self._fight.log(f"[fs] _maybe_advance_node(ch2) failed: {e}")
        try:
            self._fight.node_exits._maybe_advance_ch3_node()
        except Exception as e:
            self._fight.log(f"[fs] _maybe_advance_ch3_node failed: {e}")

    # Opens a chapter 1 room that is shared between nodes and was cleared earlier, unless a gate variable is still unmet.
    def _ready_open_cleared_room(self) -> None:
        _rk_open = (self._fight.current_floor_id, self._fight.current_room_num)
        if (self._fight.fight_end_seen and _rk_open in fight_rooms.CH1_OWNERS
                and _rk_open not in self._proactive_room_open_pushed):
            _tp_gate_unmet = self._fight.transitions._room_tp_gate_unmet(
                self._fight.current_floor_id, self._fight.current_room_num)
            if _tp_gate_unmet:
                self._fight.log(f"[fs] ch1 shared-boundary room {self._fight.current_room_num} "
                         f"(floor {self._fight.current_floor_id}) is durably cleared "
                         f"but its own exit-TP gate var(s) {_tp_gate_unmet} "
                         f"aren't satisfied yet this account -- NOT proactively "
                         f"opening (a real encounter is still pending)")
            else:
                self._proactive_room_open_pushed.add(_rk_open)
                self._fight.transitions._push_room_pass_status(1)
                self._fight.transitions._push_create_room_tp_points()
                self._fight.log(f"[fs] ch1 shared-boundary room {self._fight.current_room_num} "
                         f"(floor {self._fight.current_floor_id}) was already cleared "
                         f"(from an earlier node's own past completion) but had "
                         f"no room_pass_status/exit-TP push this session -- "
                         f"pushing now so the client's own wall actually opens")

    # Forgets the maze's conceptual room once the scene is a room other than the maze's own.
    def _ready_leave_maze(self) -> None:
        if (self._fight._maze_conceptual_room is not None
                and self._fight.current_room_num != maze_tables.SLOT_ROOMS.get(self._fight.current_floor_id)):
            self._fight.log(f"[fs] left the maze (scene_ready in room_num "
                     f"{self._fight.current_room_num}, not slot "
                     f"{maze_tables.SLOT_ROOMS.get(self._fight.current_floor_id)}) -- "
                     f"clearing _maze_conceptual_room")
            self._fight._maze_conceptual_room = None

    # Meets the finish condition of entering the room.
    def _ready_enter_condition(self) -> None:
        try:
            self._fight.scene_state._finish_event(fight_rooms.FINISH_ENTER_ROOM)
        except Exception as e:
            self._fight.log(f"[fs] derived finish-condition check failed "
                     f"(c2gs_scene_ready handling still proceeds): {e}")

    # Applies what the test rig asks for on entry: a Tome fragment level and forced magic casts.
    def _ready_test_rig_casts(self) -> None:
        if self._fight._rig_pending_fragment_level is not None:
            _eq_id, _lvl, _path = self._fight._rig_pending_fragment_level
            self._fight._rig_pending_fragment_level = None
            _rig_gs = self._fight._gate_session()
            if _rig_gs is not None:
                _rig_gs.tome_run.force_segment_level(_eq_id, _lvl, _path)
                self._fight.tome._sync_equation_magics()
        for _mid in test_rig.forced_cast_magics():
            for _huid in (list(self._fight._hero_uuid_to_buddy_id.keys()) or [self._fight.hero_uuid or 1]):
                self._fight.push("gs2c_call_scene", {
                    "method": "cast_magic", "pack_args": seri.pack(int(_huid), int(_huid), int(_mid), 1)})
            self._fight.log(f"[fs] TEST RIG force cast magic {_mid} on heroes")

    # Adds the God unit to the scene once, in the form the stage needs; a Tome stage grants its school's skill instead.
    def _ready_god_unit(self) -> None:
        if not self._fight._god_npc_synced:
            if self._fight.current_point_id in tome_data.STAGES:
                _sg = self._fight._gate_session()
                _school = _sg.tome_run.state.school if _sg is not None else None
                if self._fight.tome._curse_ring_stage_skill is None and _school is not None:
                    self._fight.squad._grant_stage_skill(int(_school))
            elif (stage_routes.INDEPENDENT.get(self._fight.current_point_id) or {}).get("minesweeper_battle"):
                self._fight.scene_sync._push_sync_scene_comm_info(npc_uuid=9999, npc_id=3001000)
                self._fight._god_npc_synced = True
            elif self._fight.current_point_id in stage_routes.WEEKLY:
                self._fight.scene_sync._push_sync_scene_comm_info(npc_uuid=9999, npc_id=WEEKLY_GOD_CHAR)
                self._fight._god_npc_synced = True
            elif (boss_data.STAGES.get(self._fight.current_point_id) or {}).get("joint"):
                self._fight.scene_sync._push_sync_scene_comm_info(npc_uuid=9999, npc_id=3001039)
                self._fight._god_npc_synced = True
            elif self._fight.stage_machine._ss_machine() is not None:
                self._fight.scene_sync._push_sync_scene_comm_info(npc_uuid=9999, npc_id=self._fight.stage_machine._ss_machine().god_npc_id())
                self._fight._god_npc_synced = True
            else:
                self._fight.scene_sync._push_sync_scene_comm_info(npc_uuid=9999)
                self._fight._god_npc_synced = True

    # Starts the delay of the test rig's combo energy where the rig asks for it.
    def _ready_rig_combo_timer(self) -> None:
        if (test_rig.combo_energy_max() and not self._fight._rig_combo_pushed and self._fight._rig_combo_due_at is None
                and self._fight._god_npc_synced and self._fight.current_point_id in tome_data.STAGES):
            self._fight._rig_combo_due_at = time.time() + 3.0
        if (test_rig.minesweeper_combo_energy() and not self._fight._rig_combo_pushed and self._fight._rig_combo_due_at is None
                and self._fight._god_npc_synced
                and (stage_routes.INDEPENDENT.get(self._fight.current_point_id) or {}).get("minesweeper_battle")):
            self._fight._rig_combo_due_at = time.time() + 3.0

    # Sets the variables that a story the retry skipped would have set, after a node continue.
    def _ready_continue_vars(self) -> None:
        _ncr = self._fight.node_exits._node_continue_recovery_vars()
        if _ncr:
            _rk_ncr = (self._fight.current_floor_id, self._fight.current_room_num)
            self._fight.room_sync_vars.setdefault(_rk_ncr, {}).update(_ncr)
            for _k_ncr, _v_ncr in _ncr.items():
                self._fight.scene_state._push_set_sync_var(_k_ncr, _v_ncr)
            self._fight.log(f"[fs] node-continue recovery: fresh retry into room "
                     f"{self._fight.current_room_num} -- forced {_ncr} (the "
                     f"story-recovery guide the retry skips would set these)")

    # Moves the hero to the position that a story the retry skipped would have moved it to, after a node continue.
    def _ready_continue_position(self) -> None:
        _nbp = self._fight.node_exits._node_continue_born_pos_override()
        if _nbp:
            self._fight._born_pos_override_applied_slids.add(self._fight.scene_state._current_scene_logic_id())
            self._fight.scene_sync._push_born_position(*_nbp)
            self._fight.log(f"[fs] node-continue recovery: fresh Continue into room "
                     f"{self._fight.current_room_num} -- teleporting hero to {_nbp} "
                     f"(the node-intro story's skipped transmit would have)")

    # Moves the hero to the exit position of the room a resume was bounced back from.
    def _ready_hazard_redirect(self) -> None:
        _hazard_redirect = getattr(self._fight, "_pending_hazard_redirect_room_id", None)
        if _hazard_redirect is not None:
            self._fight._pending_hazard_redirect_room_id = None
            _hbp = script_settings.EXIT_START_POSITIONS.get(_hazard_redirect)
            if _hbp:
                self._fight.scene_sync._push_born_position(*_hbp)
                self._fight.log(f"[fs] hazard-redirect: resume was bounced back from "
                         f"room_id={_hazard_redirect} -- teleporting hero to "
                         f"its own exit-tp position {_hbp} instead of this "
                         f"room's default entrance")
            else:
                self._fight.log(f"[fs] hazard-redirect: resume was bounced back from "
                         f"room_id={_hazard_redirect} but no ROOM_EXIT_TP_BORN_"
                         f"POS entry exists for it yet -- default entrance spawn")

    # Brings the chapter 3 sub hero back in a run that continues.
    def _ready_sub_hero(self) -> None:
        if self._fight._run_is_genuine_continue and self._fight._ch3_node_id:
            try:
                self._fight.squad._push_ch3_sub_hero_join(None)
            except Exception as e:
                self._fight.log(f"[fs] node-continue recovery: sub-hero join push "
                         f"failed: {e}")

    # Gives the scene what was saved for the room: variables, removed areas, behavior data, object visibility and prefabs.
    def _ready_sync_saved_state(self) -> None:
        self._fight.scene_sync._push_sync_tower_var()
        self._fight.scene_sync._push_sync_forever_vars()
        self._fight.scene_sync._push_sync_remove_area()
        self._fight.scene_sync._push_behavior_data_restore()
        self._fight.scene_sync._seed_first_enter_sceneobj_visible(
            (self._fight.current_floor_id, self._fight.current_room_num))
        self._fight.scene_sync._push_sync_sceneobj_visible()
        self._fight.scene_sync._push_first_enter_load_prefabs(
            (self._fight.current_floor_id, self._fight.current_room_num))

    # Opens again the doors that the room's script opened before, so the way on is there.
    def _ready_reopen_doors(self) -> None:
        _rk_appoint = (self._fight.current_floor_id, self._fight.current_room_num)
        _reopen_dirs = self._fight._appoint_tp_dirs_opened.get(_rk_appoint)
        if _reopen_dirs:
            if not self._fight.fight_end_seen:
                self._fight.fight_end_seen = True
                self._fight.transitions._push_room_pass_status(1)
            for _d, _pk in _reopen_dirs.items():
                self._fight.transitions._push_create_tp_point(_pk, _d)
            self._fight.log(f"[fs] c2gs_scene_ready: re-opened previously-unlocked "
                     f"appoint-tp dir(s) {_reopen_dirs} for room {_rk_appoint}")

    # Gives the scene its walls, obstacles, platforms and hidden effects, and records the events of its load.
    def _ready_sync_scene_objects(self) -> None:
        self._fight.scene_sync._push_clear_onenter_managed_walls()
        self._fight.scene_sync._push_sync_obstacles()
        self._fight.scene_sync._push_sync_plats()
        self._fight.scene_sync._push_sync_effect_hidden()
        self._fight.scene_sync._record_scene_load_events()

    # Queues the timelines and modules that a resumed run replays, to run on later heartbeats.
    def _ready_replay_timelines(self) -> None:
        _rk_rtl = (self._fight.current_floor_id, self._fight.current_room_num)
        if (self._fight.current_floor_id is not None
                and self._fight.current_room_num is not None
                and self._fight._log_authoritative):
            if self._fight._replay_reversible_tl.get(_rk_rtl):
                self._fight._reversible_tl_pending = self._reversible_tl_repushes
            if self._fight._replay_reversible_tl_post.get(_rk_rtl):
                self._fight._reversible_tl_post_pending = True
                self._fight._resume_chain_ready_at = (
                    time.time() + script_settings.RESUME_CHAIN_SECONDS)
            if getattr(self._fight, "_replay_rerun_func_modules", None):
                self._fight._rerun_fm_at_hb = 3
            if getattr(self._fight, "_replay_net_flips", None) and not self._fight._net_flip_at_hb:
                self._fight._net_flip_at_hb = 2

    # Answers the game, telling it how long the side story fight has already run.
    def _ready_answer(self, proto_id, session_id) -> None:
        _in_fight_sec = 0
        _ssm_sr = self._fight.stage_machine._ss_machine() if self._fight.current_point_id in sidestory.STAGES else None
        if _ssm_sr is not None and self._fight._indep_fight_start_time is not None:
            _in_fight_sec = self._fight.scene_state._indep_elapsed()
        if session_id is not None:
            self._fight.send_reply("c2gs_scene_ready", session_id, {"errcode": 0, "in_fight_sec": _in_fight_sec, "is_first_init": True}, proto_id)
        self._fight.log("[fs] answered c2gs_scene_ready")

    # Pushes the battle task when the run has none yet, or in a room that is a dialogue room.
    def _ready_battle_task(self) -> None:
        _rk_bt = (self._fight.current_floor_id, self._fight.current_room_num)
        if self._fight.current_task_id is None or _rk_bt in script_settings.DIALOG_ROOMS:
            try:
                self._fight.task_banner._push_battle_task()
            except Exception as e:
                self._fight.log(f"[fs] c2gs_scene_ready fallback battle_task "
                         f"push failed: {e}")

    # Pushes the chapter 1 node save that a dropped connection left pending, once.
    def _ready_flush_settle_ch1(self) -> None:
        if self._fight.run_audit._audit_scope() == "ch1" and self._fight.account_id:
            try:
                _pend = state_store.get_pending_settle(self._fight.account_id, "ch1")
                if _pend and _pend.get("node_id") not in self._fight._node_save_pushed_this_session:
                    self._fight._node_save_pushed_this_session.add(_pend["node_id"])
                    self._fight.log(f"[fs] resume flush: pending settle push for node "
                             f"{_pend.get('node_id')} ({_pend.get('tag')}) survived "
                             f"a disconnect -- pushing gs2c_chapter_node_save now "
                             f"on this fresh, story-free scene")
                    self._fight.node_exits._do_node_exit_settle_push(
                        {**_pend, "via": "resume-flush"})
            except Exception as e:
                self._fight.log(f"[fs] resume flush of pending settle failed: {e}")

    # Runs the chapter 2 node exit that a dropped connection left pending, once.
    def _ready_flush_settle_ch2(self) -> None:
        if self._fight.run_audit._audit_scope() == "ch2" and self._fight.account_id:
            try:
                _pend2 = state_store.get_pending_settle(self._fight.account_id, "ch2")
                if _pend2 and _pend2.get("node_id") not in self._fight._node_save_pushed_this_session:
                    self._fight._node_save_pushed_this_session.add(_pend2["node_id"])
                    self._fight.log(f"[fs] resume flush: pending ch2 settle for node "
                             f"{_pend2.get('node_id')} ({_pend2.get('tag')}) survived "
                             f"a disconnect -- running full node-exit bookkeeping "
                             f"now on this fresh, story-free scene")
                    self._fight.node_exits._do_ch2_node_exit_bookkeeping(
                        {"node_id": _pend2["node_id"], "tag": _pend2.get("tag")})
            except Exception as e:
                self._fight.log(f"[fs] resume flush of ch2 pending settle failed: {e}")

    # Audits the room the hero entered, once per room.
    def _ready_audit_room(self) -> None:
        _pos = (self._fight.current_floor_id, self._fight.current_room_num)
        if _pos != self._fight._last_audited_room and self._fight.current_room_num is not None:
            self._fight._last_audited_room = _pos
            _rd = fight_rooms.MAP_CONNECT.get(
                self._fight.current_floor_id, {}).get(self._fight.current_room_num)
            self._fight.run_audit._audit("enter_room", {
                "logic_num": (_rd or {}).get("logic_num")})

    # An EX stage starts its clock.
    def _ready_ex(self) -> None:
        if self._fight.current_point_id in stage_routes.EX:
            self._fight._ex_fight_start_time = time.time()
            self._fight.fight_end_seen = False
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] EX tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")

    # A material stage starts its clock.
    def _ready_material(self) -> None:
        if self._fight.current_point_id in material_data.STAGES:
            self._fight._material_fight_start_time = time.time()
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] MATERIAL tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")

    # A Brute Force floor starts its clock, and the run's clock when it is the first floor.
    def _ready_brute_force(self) -> None:
        if self._fight.current_point_id in brute_data.STAGES:
            now = time.time()
            self._fight._infinite_fight_start_time = now
            if self._fight._infinite_floor_idx <= 1 or self._fight._infinite_run_start_time is None:
                self._fight._infinite_run_start_time = now
            self._fight.fight_end_seen = False
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] INFINITE tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")

    # A character tutorial floor begins.
    def _ready_buddy_teach(self) -> None:
        if self._fight.current_point_id in tutorial_data.STAGES:
            self._fight.fight_end_seen = False
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] BUDDY_TEACH tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")

    # A boss challenge starts its clock.
    def _ready_boss(self) -> None:
        if self._fight.current_point_id in boss_data.STAGES:
            self._fight._boss_fight_start_time = time.time()
            self._fight.fight_end_seen = False
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] BOSS tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")

    # A version event stage starts its clock.
    def _ready_stellar(self) -> None:
        if self._fight.current_point_id in stellar_data.STAGES:
            self._fight._version_episode_fight_start_time = time.time()
            self._fight.fight_end_seen = False
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] VERSION_EPISODE tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")

    # A Tome of Fate fight begins: restores a saved run, seeds a quick fight and sets the timers of the ultimate and the re-cast.
    def _ready_tome(self) -> None:
        if self._fight.current_point_id in tome_data.STAGES:
            self._fight.fight_end_seen = False
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] CURSE_RING tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")
            _was_restored = self._fight.tome._curse_restore_done
            try:
                self._fight.tome._curse_restore_snapshot()
            except Exception as e:
                self._fight.log(f"[fs] CURSE_RING snapshot restore failed: {e}")
            try:
                if not self._fight.tome._curse_restored:
                    self._fight.tome._curse_seed_quick_build()
            except Exception as e:
                self._fight.log(f"[fs] CURSE_RING quick fight seeding failed: {e}")
            if self._fight.tome._curse_quick_seeded:
                self._fight.tome._curse_quick_fight_start = time.time()
            if self._fight.tome._ult_refresh_pending and self._fight.tome._ult_refresh_due_at is None:
                self._fight.tome._ult_refresh_due_at = time.time() + 2.0
            if _was_restored and self._fight.tome._curse_recast_pending:
                self._fight.tome._curse_recast_pending = False
                self._fight.tome._curse_recast_due_at = time.time() + 2.5
            try:
                self._fight.tome._push_curse_data()
            except Exception as e:
                self._fight.log(f"[fs] CURSE_RING gs2c_curse_data push failed: {e}")

    # A character trial starts its clock.
    def _ready_buddy_tryout(self) -> None:
        if self._fight.current_point_id in stage_routes.BUDDY_TRYOUT:
            self._fight._buddy_tryout_fight_start_time = time.time()
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] BUDDY_TRYOUT tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")

    # A Head Librarian stage starts its clock, clears its tallies and sets the God skill.
    def _ready_librarian(self) -> None:
        if self._fight.current_point_id in librarian_data.STAGES:
            self._fight._linear_fight_start_time = time.time()
            self._fight._linear_blow_count = 0
            self._fight._linear_magic_hist = {}
            self._fight._linear_condition_progress = {}
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] LINEAR tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")
            _lin = librarian_data.STAGES[self._fight.current_point_id]
            _glv = 8 if _lin.get("difficulty") == "Nightmare" else 6
            try:
                self._fight.squad._push_scene_skill(3001039, _glv)
                self._fight.squad._push_enable_god_skill(True)
            except Exception as e:
                self._fight.log(f"[fs] LINEAR god-skill push failed "
                         f"(scene_ready handling still proceeds): {e}")

    # An independent stage starts or continues its clock and tells its side story machine.
    def _ready_independent(self) -> None:
        if self._fight.current_point_id in stage_routes.INDEPENDENT:
            if not (self._fight.stage_machine._ss_machine() is not None and self._fight._indep_fight_start_time is not None):
                self._fight._indep_paused_at = None
                self._fight._indep_fight_start_time = time.time()
            self._fight._linear_condition_progress = {}
            self._fight.fight_end_seen = False
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] INDEPENDENT tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")
            _ssm_r = self._fight.stage_machine._ss_machine()
            if _ssm_r is not None:
                try:
                    _ssm_r.on_scene_ready()
                except Exception as e:
                    self._fight.log(f"[fs] side-story scene_ready failed (scene_ready handling still proceeds): {e}")

    # A Trial of Prophecy stage starts its clock.
    def _ready_trial(self) -> None:
        if self._fight.current_point_id in stage_routes.TRIAL:
            self._fight._trial_fight_start_time = time.time()
            self._fight._trial_wave_start = None
            self._fight.fight_end_seen = False
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] TRIAL tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")

    # A weekly stage starts its clock, clears its tallies and pushes its stage buffs.
    def _ready_weekly(self) -> None:
        if self._fight.current_point_id in stage_routes.WEEKLY:
            self._fight._weekly_fight_start_time = time.time()
            self._fight._weekly_wave_start = None
            self._fight._weekly_ct_start, self._fight._weekly_pause_total, self._fight._weekly_pause_since, self._fight._weekly_last_kill = None, 0.0, None, None
            self._fight._weekly_hp_max = {}
            self._fight.fight_end_seen = False
            try:
                self._fight.scene_state._push_tower_mark_statuses(False)
            except Exception as e:
                self._fight.log(f"[fs] WEEKLY tower_mark_statuses push failed "
                         f"(scene_ready handling still proceeds): {e}")
            try:
                self._fight.combat._weekly_push_stage_buffs()
            except Exception as e:
                self._fight.log(f"[fs] WEEKLY stage buff push failed (scene_ready handling still proceeds): {e}")

    # Clears the damage, death and enemy tallies of the fight, which starts anew.
    def _ready_reset_tallies(self) -> None:
        self._fight._damage_tally = {}
        self._fight._train = self._fight.training._train_new(True)
        self._fight._hud_stop_use_time = None
        self._fight._hero_hit_magics = {}
        self._fight._npc_info = {}
        self._fight._last_damager = {}
        self._fight._magic_damage_count = 0
        self._fight._died_hero_uuids = set()
        self._fight._revived_hero_uuids = set()
        self._fight._scene_enemy_ids = set()

    # A Brute Force fight gets its entry buffs.
    def _ready_infinite_buffs(self) -> None:
        if self._fight.current_point_id in brute_data.STAGES:
            try:
                self._fight.combat._apply_infinite_entry_buffs()
            except Exception as e:
                self._fight.log(f"[fs] INFINITE entry-buff apply failed "
                         f"(scene_ready handling still proceeds): {e}")

    # A minesweeper battle gets its buffs.
    def _ready_minesweeper_buffs(self) -> None:
        if (stage_routes.INDEPENDENT.get(self._fight.current_point_id) or {}).get("minesweeper_battle"):
            try:
                self._fight.combat._apply_minesweeper_buffs()
            except Exception as e:
                self._fight.log(f"[fs] MINESWEEPER buff apply failed (scene_ready handling still proceeds): {e}")

    # Opens again the stage chests that were unlocked and not yet opened, and the quiz chest of the room that was solved.
    def _ready_room_chests(self) -> None:
        try:
            _unl = (set(state_store.get_unlocked_box_ids(self._fight.account_id))
                    if self._fight.account_id else set()) | self._fight._unlocked_boxes
            if _unl:
                _op = (set(state_store.get_opened_box_ids(self._fight.account_id))
                       if self._fight.account_id else set())
                _rid = None
                _rd = fight_rooms.MAP_CONNECT.get(
                    self._fight.current_floor_id, {}).get(self._fight.current_room_num)
                _rid = _rd["logic_num"] if _rd else None
                _room_chests = {c.get("treasure_chest_id")
                                for c in ((fight_rooms.ROOM_EVENTS.get(_rid) or {}).get("chests") or [])}
                for _b in _unl:
                    if _b in _room_chests and _b not in _op:
                        self._fight.scene_state._push_episode_box_state(int(_b), True)
        except Exception as e:
            self._fight.log(f"[fs] locked-chest re-unlock check failed: {e}")
        try:
            _gc = self._fight.scene_sync._room_guide_chest()
            if _gc:
                _gv = str(_gc["chest_id"])
                _rk = (self._fight.current_floor_id, self._fight.current_room_num)
                if _gv in (self._fight._forever_vars.get(_rk) or set()):
                    if _gc.get("prop_npc_id"):
                        self._fight.scene_sync._push_remove_functional_npc(int(_gc["prop_npc_id"]))
                    self._fight.scene_sync._push_guide_chest(_gc["chest_id"],
                                           _gc.get("pos_key") or "NPC1")
        except Exception as e:
            self._fight.log(f"[fs] BoxGuide chest resume check failed: {e}")

    # Puts back the NPCs that were not yet talked to, in a room that was cleared earlier.
    # The client does not respawn them itself, so the server adds them again.
    # An NPC whose consumed marker is already set is left out.
    def _ready_restore_npcs(self) -> None:
        _rk = (self._fight.current_floor_id, self._fight.current_room_num)
        _room_first_enter = bool(
            (self._fight.room_sync_vars.get(_rk) or {}).get("first_enter"))
        _scope_now = self._fight.run_audit._audit_scope()
        if _scope_now in ("ch1", "ch2"):
            _restore_npcs_ok = _room_first_enter
        else:
            _restore_npcs_ok = (
                _rk in self._fight._cleared_rooms
                and (_rk in self._fight._room_func_npcs or _room_first_enter))
        if _rk in maze_tables.REPLAYED_ROOMS:
            pass
        elif _restore_npcs_ok:
            _merged = {}
            _ln = None
            _rd = fight_rooms.MAP_CONNECT.get(
                self._fight.current_floor_id, {}).get(self._fight.current_room_num)
            _ln = _rd["logic_num"] if _rd else self._fight.current_room_num
            _evi = (fight_rooms.ROOM_EVENTS.get(int(_ln))
                    if _ln is not None else None)
            _slid = _evi.get("scene_logic_id") if _evi else None
            if _room_first_enter and _slid:
                _gated = room_index.NPC_EVENTS.get(_slid, {})
                _svars = self._fight.scene_state._current_scene_vars()
                for _fe in room_index.FIRST_ENTRY_NPCS.get(_slid, []):
                    _evs = _gated.get(_fe["npc_id"], [])
                    if not any(_e.get("cv") for _e in _evs):
                        continue
                    if any(_e.get("fmv") and _svars.get(_e["fmv"]) for _e in _evs):
                        self._fight.log(f"[fs] backtrack restore: NPC {_fe['npc_id']} "
                                 f"in {_rk} already consumed (marker set) -- not restoring")
                        continue
                    _merged[_fe["npc_id"]] = {
                        "pos_key": _fe["pos_key"],
                        "rotation": _fe["rotation"],
                        "name": _fe["name"],
                    }
            for _nid, _info in (self._fight._room_func_npcs.get(_rk) or {}).items():
                _merged[_nid] = _info
            _restored = []
            for _nid, _info in _merged.items():
                if (self._fight.current_floor_id, self._fight.current_room_num,
                        _nid) in self._fight._interacted_npc_ids:
                    continue
                self._fight.scene_sync._push_add_functional_npc(
                    _nid, _info["pos_key"], _info["rotation"], False,
                    {"name": _info["name"]} if _info.get("name") else {})
                _restored.append(_nid)
            if _restored:
                self._fight.log(f"[fs] c2gs_scene_ready: backtrack into cleared room "
                         f"{_rk} -- restored {len(_restored)} un-consumed "
                         f"functional NPC(s) the client won't respawn ({_restored})")

    # Finishes the maze that the hero left by a punishment room: unlocks its route and advances the task.
    def _ready_maze_completion(self) -> None:
        if self._fight._pending_maze_completion is not None:
            origin_floor_id, origin_room_num = self._fight._pending_maze_completion
            self._fight._pending_maze_completion = None
            unlock = maze_tables.UNLOCKS_ON_FINISH.get((origin_floor_id, origin_room_num))
            if unlock:
                room_num, target_room_num = unlock
                self._fight.transitions._push_update_lock_info(room_num, target_room_num, True)
                if self._fight.account_id:
                    state_store.set_route_status(
                        self._fight.account_id, origin_floor_id,
                        room_num, target_room_num, True)
                    self._fight.run_audit._audit("route_status", {
                        "a": room_num, "b": target_room_num, "open": True})
            if getattr(self._fight, "current_task_id", None) == 101101:
                try:
                    next_tasks = task_data.BATTLE_TASKS_BY_FLOOR.get(self._fight.current_floor_id) or []
                    next_task = next((t for t in next_tasks if t["task_id"] == 101102), None)
                    task_list = [
                        {"id": 101101, "state": 3, "progress": [], "dur_value": 0},
                    ]
                    mark_task = 101101
                    if next_task:
                        task_list.append(
                            {"id": 101102, "state": 2, "progress": [], "dur_value": 0})
                        mark_task = 101102
                        self._fight.current_task_id = 101102
                    self._fight.push("gs2c_battle_task_list", {"task_list": task_list, "mark_task": mark_task})
                    if next_task:
                        self._fight.run_audit._audit("task", {"from": 101101, "to": 101102,
                                             "desc": next_task.get("desc", "")})
                    self._fight.log(f"[fs] maze-complete (deferred, on landing): task "
                             f"101101 -> COMPLETE"
                             + (f", 101102 -> RECEIVE (desc={next_task.get('desc')!r})"
                                if next_task else " (no 101102 entry found for this floor)"))
                except Exception as e:
                    self._fight.log(f"[fs] maze-complete deferred task advance failed: {e}")

    # Sends the God skill to a chapter run that already had it, when its pendant was earned.
    def _ready_god_skill(self) -> None:
        if self._fight._known_god_skill_level > 0 and self._fight.current_point_id is None:
            if self._fight._ch2_node_id is not None or self._fight._ch3_node_id is not None:
                _cn = self._fight._ch2_node_id or self._fight._ch3_node_id
                _cc = "ch2" if self._fight._ch2_node_id else "ch3"
                self._fight.squad._push_scene_skill(3001039, self._fight._known_god_skill_level)
                self._fight.squad._push_enable_god_skill(True)
                self._fight.log(f"[fs] god-skill proactive push ({_cc} node "
                         f"{_cn}, lv={self._fight._known_god_skill_level})")
            elif maze_tables.PENDANT_ROOM in self._fight._cleared_rooms:
                self._fight.squad._push_scene_skill(3001039, self._fight._known_god_skill_level)
                self._fight.squad._push_enable_god_skill(True)
                self._fight.log(f"[fs] god-skill proactive push (ch1, "
                         f"lv={self._fight._known_god_skill_level}) -- "
                         f"{maze_tables.PENDANT_ROOM}/101107 is durably cleared")
            else:
                self._fight.log(f"[fs] god-skill proactive push SKIPPED "
                         f"(known_lv={self._fight._known_god_skill_level}) -- "
                         f"{maze_tables.PENDANT_ROOM}/101107 not yet cleared this "
                         f"run/account; pendant's real grant is tied to "
                         f"that room's own wave-kill completion (node "
                         f"6's 1-3 ending)")

    # Tells the game the maze's progress and lights the right door.
    def _ready_maze_progress(self) -> None:
        _mzref = self._fight.transitions._maze_ref_room_num()
        if (self._fight.current_floor_id, _mzref) in maze_tables.CORRECT_DOORS:
            self._fight.transitions._push_update_maze_data(
                **self._fight.transitions._maze_progress_push_kwargs(
                    self._fight.current_floor_id, _mzref,
                    self._fight._maze_evacuate_cnt,
                    maze_tables.PROGRESS_LIMITS.get(
                        (self._fight.current_floor_id, _mzref), maze_tables.LIBRARY_PICKS)))
            correct_answer = maze_tables.CORRECT_DOORS.get((self._fight.current_floor_id, self._fight.current_room_num))
            if correct_answer:
                self._fight.transitions._push_navigator_effect(correct_answer, is_open=True)
