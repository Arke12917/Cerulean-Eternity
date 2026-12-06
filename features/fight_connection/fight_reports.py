# The scene calls that report what the player or the scene is doing: positions, clocks, attributes and co-op.

import time

from features.story_data import routes as stage_routes
from core import seri
from features.story_data import sidestory
from features.stage_machines import side_story_machine
from features.material_stages import data as material_data
from features.head_librarian import data as librarian_data
from features.boss_challenge import data as boss_data
from core.scene_router import QUIET_METHODS, STOP
from core.scene_router import SceneCall
from features.coop import enemies as coop_enemies
from features.coop import ghosts as coop_ghosts
from features.coop import synced_start as coop_synced_start


# The scene report behaviour of the scene saves.
class SceneReports:
    # Scene calls coop_*: hands the co-op messages of this player to the co-op lobby, which relays them to the other players.
    def _scene_coop_pos_etc(self, call: SceneCall):
        method = call.method
        body = call.request.body
        if method in ("coop_pos", "coop_ready", "coop_npc_new", "coop_npc_pos", "coop_anim", "coop_cutin", "coop_npc_hp", "coop_hit", "coop_act", "coop_died", "coop_hold", "coop_loaded", "coop_wave", "coop_wave_failed", "coop_foe"):
            try:
                if method == "coop_pos":
                    coop_synced_start.relay_pos(self._fight, seri.unpack(body["pack_args"]))
                elif method == "coop_npc_new":
                    coop_enemies.relay_npc_new(self._fight, seri.unpack(body["pack_args"]))
                elif method == "coop_npc_pos":
                    coop_enemies.relay_npc_pos(self._fight, seri.unpack(body["pack_args"]))
                elif method == "coop_anim":
                    coop_ghosts.relay_anim(self._fight, seri.unpack(body["pack_args"]))
                elif method == "coop_cutin":
                    coop_ghosts.relay_cutin(self._fight, seri.unpack(body["pack_args"]))
                elif method == "coop_npc_hp":
                    coop_enemies.relay_npc_hp(self._fight, seri.unpack(body["pack_args"]))
                elif method == "coop_hit":
                    coop_enemies.relay_hit(self._fight, seri.unpack(body["pack_args"]))
                elif method == "coop_act":
                    coop_enemies.relay_act(self._fight, seri.unpack(body["pack_args"]))
                elif method == "coop_died":
                    coop_ghosts.relay_died(self._fight)
                elif method == "coop_hold":
                    coop_synced_start.relay_hold(self._fight)
                elif method == "coop_loaded":
                    coop_synced_start.relay_loaded(self._fight)
                elif method == "coop_foe":
                    coop_enemies.relay_foe(self._fight, seri.unpack(body["pack_args"]))
                elif method in ("coop_wave", "coop_wave_failed"):
                    coop_synced_start.relay_wave(self._fight, seri.unpack(body["pack_args"]), failed=method == "coop_wave_failed")
                else:
                    coop_synced_start.relay_ready(self._fight)
            except Exception as e:
                self._fight.log(f"[coop] relay_pos failed: {e}")
            return STOP

    # Scene call fight_end, first handler: tells the co-op lobby that this player's fight ended.
    def _scene_fight_end(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "fight_end":
            try:
                coop_enemies.relay_fight_end(self._fight, body)
            except Exception as e:
                self._fight.log(f"[coop] relay_fight_end failed: {e}")

    # Scene call handler for every method: logs that the call was received and left alone, except a quiet method.
    def _scene_log_call(self, call: SceneCall) -> None:
        method = call.method
        if method in QUIET_METHODS:
            return
        self._fight.log(f"[fs] absorbed c2gs_call_scene method={method!r}")

    # Scene call handler for every method: hands the task calls of a side story to the side story machine.
    def _scene_any(self, call: SceneCall):
        method = call.method
        body = call.request.body
        _ssm_c = self._fight.stage_machine._ss_machine()
        if _ssm_c is not None and method in side_story_machine.TASK_METHODS:
            try:
                _ssm_c.on_task_call(method, body)
            except Exception as e:
                self._fight.log(f"[fs] side-story {method} failed: {e}")
            return STOP

    # Scene call check_attrs, first handler: takes a hero's attribute report.
    def _scene_check_attrs(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "check_attrs":
            try:
                _ca = seri.unpack(body.get("pack_args", ""))
                if len(_ca) > 2 and isinstance(_ca[2], dict):
                    self._fight.scene_state._on_attr_report(_ca[0], _ca[2])
            except Exception as e:
                self._fight.log(f"[fs] check_attrs decode failed: {e}")

    # Scene call check_attrs, second handler: pushes a Tome run's saved hit points the first time the game reports attributes.
    def _scene_check_attrs_2(self, call: SceneCall) -> None:
        method = call.method
        if method == "check_attrs" and not self._fight.tome._curse_hp_pushed_early:
            self._fight.tome._curse_hp_pushed_early = True
            self._fight.tome._curse_push_saved_hp_early()

    # Scene call stop_fight_time, first handler: keeps the HUD timer's stop time on stages whose clear time is read from it.
    def _scene_stop_fight_time(self, call) -> None:
        method = call.method
        body = call.request.body
        if method == "stop_fight_time" and (self._fight.current_point_id in boss_data.STAGES or self._fight.current_point_id in stage_routes.EX
                                            or self._fight.current_point_id in librarian_data.STAGES or self._fight.current_point_id in material_data.STAGES):
            try:
                _sa = seri.unpack(body.get("pack_args", "")) or []
                _sv = float(_sa[1]) if len(_sa) > 1 and _sa[1] is not None else None
                if _sv is not None and _sv > 0:
                    self._fight._hud_stop_use_time = _sv
            except Exception as e:
                self._fight.log(f"[fs] stop_fight_time decode failed: {e}")

    # Scene call stop_fight_time, second handler: pauses the side story stage clock.
    def _scene_stop_fight_time_2(self, call: SceneCall) -> None:
        method = call.method
        if method == "stop_fight_time" and self._fight._indep_paused_at is None and self._fight._indep_fight_start_time is not None                     and self._fight.current_point_id in sidestory.STAGES:
            self._fight._indep_paused_at = time.time()

    # Scene call start_fight_time: starts or resumes the stage clock, sends the game its elapsed time, and starts the wave clocks.
    def _scene_start_fight_time(self, call: SceneCall) -> None:
        method = call.method
        if method == "start_fight_time":
            _use_time = 0
            _ssm_ft = self._fight.stage_machine._ss_machine() if self._fight.current_point_id in sidestory.STAGES else None
            if _ssm_ft is not None:
                if not getattr(_ssm_ft, "stage_timer_started", False):
                    _ssm_ft.stage_timer_started = True
                    self._fight._indep_fight_start_time = time.time()
                elif self._fight._indep_fight_start_time is not None:
                    if self._fight._indep_paused_at is not None:
                        self._fight._indep_fight_start_time += time.time() - self._fight._indep_paused_at
                        self._fight._indep_paused_at = None
                    _use_time = self._fight.scene_state._indep_elapsed()
            try:
                pack_args = seri.pack(_use_time)
                self._fight.push("gs2c_call_scene", {
                    "method": "start_fight_timer",
                    "pack_args": pack_args,
                    })
                self._fight.log(f"[fs] pushed gs2c_call_scene start_fight_timer (use_time={_use_time})")
            except Exception as e:
                self._fight.log(f"[fs] push start_fight_timer failed: {e}")
            if self._fight.current_point_id in stage_routes.WEEKLY and self._fight._weekly_wave_start is None:
                self._fight._weekly_wave_start = time.time()
            if self._fight.current_point_id in stage_routes.TRIAL and self._fight._trial_wave_start is None:
                self._fight._trial_wave_start = time.time()

    # Scene call handler for every method: keeps the weekly stage's wave clock, its pauses and its last kill.
    def _scene_any_2(self, call: SceneCall) -> None:
        method = call.method
        if self._fight.current_point_id in stage_routes.WEEKLY:
            if method == "start_ct_timer":
                self._fight._weekly_ct_start = time.time()
                self._fight._weekly_pause_total, self._fight._weekly_pause_since, self._fight._weekly_last_kill = 0.0, None, None
            elif method == "combine_suspend_fight_time" and self._fight._weekly_ct_start is not None and self._fight._weekly_pause_since is None:
                self._fight._weekly_pause_since = time.time()
            elif method == "combine_continue_fight_time" and self._fight._weekly_pause_since is not None:
                self._fight._weekly_pause_total += time.time() - self._fight._weekly_pause_since
                self._fight._weekly_pause_since = None
            elif method == "wave_monster_all_killed":
                self._fight._weekly_last_kill = time.time()

    # Scene call report_player_blow_cnt: counts the hits the player took, for the stage that rates them.
    def _scene_report_player_blow_cnt(self, call) -> None:
        method = call.method
        body = call.request.body
        if method == "report_player_blow_cnt":
            try:
                args = seri.unpack(body.get("pack_args", "")) or []
                inc = int(args[0]) if args and isinstance(args[0], (int, float)) else 1
                self._fight._linear_blow_count += max(1, inc)
                self._fight.log(f"[fs] report_player_blow_cnt -> total hits taken "
                         f"= {self._fight._linear_blow_count}")
            except Exception as e:
                self._fight.log(f"[fs] report_player_blow_cnt decode failed: {e}")

    # Scene call report_position: records where the hero stands in the audit.
    def _scene_report_position(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "report_position":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                _pos = decoded_args[0] if len(decoded_args) > 0 else None
                if isinstance(_pos, dict):
                    _x, _y, _z = _pos.get(1), _pos.get(2), _pos.get(3)
                elif isinstance(_pos, (list, tuple)) and len(_pos) >= 3:
                    _x, _y, _z = _pos[0], _pos[1], _pos[2]
                else:
                    _x = _y = _z = None
                if (_x is not None and _y is not None and _z is not None
                        and self._fight.current_floor_id is not None
                        and self._fight.current_room_num is not None):
                    self._fight.run_audit._audit("hero_pos", {"x": _x, "y": _y, "z": _z})
                    self._fight.log(f"[fs] report_position x={_x} y={_y} z={_z} "
                             f"for room_num={self._fight.current_room_num} -- "
                             f"persisted")
                else:
                    self._fight.log(f"[fs] report_position: unusable payload "
                             f"{decoded_args!r} (no current room or bad shape)")
            except Exception as e:
                self._fight.log(f"[fs] report_position pack_args decode failed: {e}")
