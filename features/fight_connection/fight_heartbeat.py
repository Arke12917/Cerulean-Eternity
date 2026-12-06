# The heartbeat of a fight: each beat answers the game and releases whatever has waited long enough.

from typing import TYPE_CHECKING
import time

from features.story_data import chapter3 as story_ch3
from features.story_data import routes as stage_routes
from features.chapter_nodes import data as chapter_nodes
import test_rig
import combo_push

from features.room_scripts.fight_interact import NpcInteract
from core.router import Request
from core.router import Router

if TYPE_CHECKING:
    from fighted import Session as FightSession


# The heartbeat of one fight connection.
class Heartbeat(NpcInteract):
    # `fight` is the fight session whose heartbeat this is.
    def __init__(self, fight: "FightSession") -> None:
        self._fight = fight    # the fight session this belongs to
        self.TP_SETTLE_HINT_FALLBACK_SECONDS = 4.0    # seconds the heartbeat leaves a door's node to the game's own room change request before it settles the node itself
        self._combo_push_seen = combo_push.current()[0]    # the number of the last test rig combo push that was sent, so each is sent once; it starts at the current one

    # Tells `router` which messages this feature answers.
    def register(self, router: Router) -> None:
        router.add("c2gs_heartbeat_fs", self._on_heartbeat_fs)
        router.add("c2gs_heartbeat_fs_ack", self._on_heartbeat_fs_ack)
        router.add("c2gs_interact_with_npc", self._on_interact_with_npc)

    # Answers the game's heartbeat, and with it does whatever has come due.
    # The training tally is flushed, timers fire, held-back pushes are released after their waits and deferred syncs run.
    def _on_heartbeat_fs(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        if session_id is not None:
            self._fight.send_reply("c2gs_heartbeat_fs", session_id, {"errcode": 0, "server_rproto_recv_num": 0}, proto_id)
        self._fight.training._train_flush(force=self._fight._train["dirty"])
        self._beat_appoint_rejoin()
        self._beat_tome_timers()
        self._beat_combo_push()
        self._beat_rig_combo()
        self._beat_battle_task()
        self._beat_node_exit_defer()
        self._beat_shared_boundary()
        self._beat_settle_hint()
        self._beat_reveal_doors()
        self._beat_close_air_walls()
        self._beat_scene_syncs()

    # Releases the companion rejoin that has waited a second for the game's removal report.
    def _beat_appoint_rejoin(self) -> None:
        _arw = getattr(self._fight, "_appoint_rejoin_wait", None)
        if _arw and time.time() - _arw["since"] > 1.0:
            self._fight.squad._flush_appoint_rejoin("safety cap, no removal report from the client")

    # Fires the Tome of Fate timers that are due: the ultimate refresh and the deferred magic re-cast.
    def _beat_tome_timers(self) -> None:
        if self._fight.tome._ult_refresh_due_at is not None and time.time() >= self._fight.tome._ult_refresh_due_at:
            self._fight.tome._curse_refresh_ultimate()
        if self._fight.tome._curse_recast_due_at is not None and time.time() >= self._fight.tome._curse_recast_due_at:
            self._fight.tome._curse_recast_due_at = None
            try:
                self._fight.tome._curse_recast_magics()
            except Exception as e:
                self._fight.log(f"[fs] CURSE_RING deferred magic re-cast failed: {e}")

    # Sends the test rig's combo amount when a new one was pushed and the God unit is in the scene.
    def _beat_combo_push(self) -> None:
        _cp_seq, _cp_amt = combo_push.current()
        if _cp_seq > self._combo_push_seen:
            if self._fight._god_npc_synced:
                self._combo_push_seen = _cp_seq
                self._fight.combat._rig_push_combo_amount(_cp_amt)

    # Sends the combo energy of the test rig once its delay is over.
    def _beat_rig_combo(self) -> None:
        if self._fight._rig_combo_due_at is not None and time.time() >= self._fight._rig_combo_due_at:
            self._fight._rig_combo_due_at = None
            self._fight._rig_combo_pushed = True
            if (stage_routes.INDEPENDENT.get(self._fight.current_point_id) or {}).get("minesweeper_battle"):
                self._fight.combat._rig_push_combo_amount(test_rig.minesweeper_combo_energy())
            else:
                self._fight.combat._rig_push_combo_energy()

    # Pushes the battle task that waited for a guide, when the safety wait is over.
    def _beat_battle_task(self) -> None:
        if self._fight.battle_task_pending and self._fight.battle_task_pending_since is not None:
            elapsed = time.time() - self._fight.battle_task_pending_since
            if elapsed >= self._fight.BATTLE_TASK_DEFER_SECONDS:
                self._fight.log(f"[fs] battle_task SAFETY-NET timer elapsed "
                         f"({elapsed:.1f}s >= {self._fight.BATTLE_TASK_DEFER_SECONDS}s, "
                         f"still-pending guide_ids={sorted(self._fight._battle_task_pending_guide_ids)}) "
                         f"-- pushing deferred battle_task now (real completion signal "
                         f"never arrived)")
                self._fight.task_banner._push_battle_task()
                self._fight.battle_task_pending = False
                self._fight.battle_task_pending_since = None
                self._fight._battle_task_pending_guide_ids = set()

    # Releases the node exit that waited for a story end, when the longest wait is over.
    def _beat_node_exit_defer(self) -> None:
        if self._fight._pending_node_exit is not None:
            total_elapsed = time.time() - self._fight._pending_node_exit_defer_started
            if total_elapsed >= self._fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS:
                node_exit = self._fight._pending_node_exit
                self._fight._pending_node_exit = None
                self._fight._pending_node_exit_defer_started = None
                self._fight.log(f"[fs] node-exit defer released (max wait "
                         f"{self._fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS}s exceeded, "
                         f"on_story_end never arrived) -- pushing gs2c_"
                         f"chapter_node_save/unlock now for node "
                         f"{node_exit['node_id']} ({node_exit['tag']})")
                if node_exit.get("sc"):
                    self._fight.stage_machine._ss_machine().do_node_exit(node_exit)
                elif node_exit.get("ch2"):
                    self._fight.node_exits._do_ch2_node_exit_bookkeeping(node_exit)
                elif node_exit.get("ch3"):
                    self._fight.node_exits._do_ch3_node_exit_bookkeeping(node_exit)
                else:
                    self._fight.node_exits._do_node_exit_settle_push(node_exit)

    # Passes the chapter 3 room that waited for a story end, when the longest wait is over.
    def _beat_shared_boundary(self) -> None:
        if self._fight._pending_ch3_shared_boundary_room is not None:
            _sb_elapsed = time.time() - self._fight._pending_ch3_shared_boundary_defer_started
            if _sb_elapsed >= self._fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS:
                _pf, _pr = self._fight._pending_ch3_shared_boundary_room
                self._fight._pending_ch3_shared_boundary_room = None
                self._fight._pending_ch3_shared_boundary_defer_started = None
                self._fight.fight_end_seen = True
                self._fight._cleared_rooms.add((_pf, _pr))
                self._fight.transitions._push_room_pass_status(1)
                if story_ch3.STORY.gap_after.get(self._fight._ch3_node_id):
                    self._fight.log(f"[fs] ch3 shared-boundary settle defer released "
                             f"(max wait exceeded) for room {_pr} -- node "
                             f"{self._fight._ch3_node_id} exits to settle/menu; "
                             f"room_pass_status only, no exit-TP")
                else:
                    self._fight.transitions._push_create_room_tp_points()
                    self._fight.log(f"[fs] ch3 shared-boundary settle defer released "
                             f"(max wait {self._fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS}s "
                             f"exceeded, on_story_end never arrived) -- pushing "
                             f"room_pass_status/TPs now for room {_pr}")

    # Settles the node that a door was meant to settle, when neither of the two usual ways did within the wait.
    def _beat_settle_hint(self) -> None:
        if self._fight._tp_settle_hint is not None:
            _h = self._fight._tp_settle_hint
            if time.time() - _h.get("ts", 0) >= self.TP_SETTLE_HINT_FALLBACK_SECONDS:
                self._fight._tp_settle_hint = None
                _key = (_h["floor_id"], _h["room_num"], _h["tp_dir"])
                _ne = chapter_nodes.NODE_SETTLE_ON_TP.get(_key)
                if _ne is not None and self._fight.account_id:
                    self._fight.log(f"[fs] tp_settle_hint fallback {_key} -- 221 + "
                             f"judge_tp inline both missed, settling "
                             f"{_ne['chapter']} node {_ne['node_id']} "
                             f"({_ne['tag']}) now")
                    try:
                        if _ne["chapter"] == "ch2":
                            self._fight.node_exits._handle_ch2_node_exit(_ne)
                        elif _ne["chapter"] == "ch3":
                            self._fight.node_exits._handle_ch3_node_exit(_ne)
                        else:
                            self._fight.node_exits._handle_node_exit_bookkeeping(
                                {**_ne, "via": "tp_settle_hint_fallback"})
                    except Exception as e:
                        self._fight.log(f"[fs] tp_settle_hint fallback settle failed: {e}")

    # Shows the exit doors that were created and wait to be shown.
    def _beat_reveal_doors(self) -> None:
        if self._fight._tp_points_to_reveal:
            for tp_dir in self._fight._tp_points_to_reveal:
                self._fight.transitions._push_show_tp_point_effect(tp_dir)
            self._fight._tp_points_to_reveal = []

    # Closes the air wall groups that wait to be closed.
    def _beat_close_air_walls(self) -> None:
        if self._fight._air_wave_groups_to_close:
            for _gid in self._fight._air_wave_groups_to_close:
                self._fight.scene_state._push_close_air_wave_group(_gid)
            self._fight._air_wave_groups_to_close = []

    # Runs the scene syncs that were deferred by a number of heartbeats, once their count runs out.
    def _beat_scene_syncs(self) -> None:
        if self._fight._reversible_tl_pending:
            self._fight.scene_sync._push_sync_reversible_timelines()
            self._fight._reversible_tl_pending -= 1
        if self._fight._rerun_fm_at_hb:
            self._fight._rerun_fm_at_hb -= 1
            if self._fight._rerun_fm_at_hb == 0:
                self._fight.scene_sync._push_rerun_func_modules()
        if self._fight._net_flip_at_hb:
            self._fight._net_flip_at_hb -= 1
            if self._fight._net_flip_at_hb == 0:
                self._fight.scene_sync._push_net_reversible_flips()
        if self._fight._reversible_tl_post_pending:
            if (self._fight._resume_chain_ready_at is not None
                    and time.time() >= self._fight._resume_chain_ready_at):
                self._fight.scene_sync._push_sync_reversible_timelines(post=True)
                self._fight._reversible_tl_post_pending = False
                self._fight._resume_chain_ready_at = None

    # Takes the game's answer to the server's own heartbeat; nothing is done with it.
    def _on_heartbeat_fs_ack(self, request: Request) -> None:
        return
