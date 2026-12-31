# The fight end calls of a fight: the scene reports the end, and each kind of stage settles it its own way.

from typing import TYPE_CHECKING
import time

from features.story_data import chapter2 as story_ch2, chapter3 as story_ch3
from features.story_data import routes as stage_routes
from features.tome_of_fate import fight_data as tome_fight
from features.story_mazes import data as maze_tables
from features.fight_rooms import data as fight_rooms
from features.chapter_nodes import data as chapter_nodes
import state_store
from core import seri
from features.stellar_resonance import data as stellar_data
from features.tome_of_fate import data as tome_data
from features.material_stages import data as material_data
from features.head_librarian import data as librarian_data
from features.brute_force import data as brute_data
from features.boss_challenge import data as boss_data
from features.character_tutorial import data as tutorial_data
from core.stage_result import StageResult
from core.scene_router import SceneCall

if TYPE_CHECKING:
    from gated import Session as GateSession


# The values the game packed into a fight end report, or an empty list when there are none or they do not unpack.
# `body` is the fight end report; its first value is False when the fight was lost and its third is the game's own clock.
def _pack_args(body: dict):
    try:
        return seri.unpack(body.get("pack_args", "")) or []
    except Exception:
        return []


# The fight time on the game's own clock, from the third value of the report, or None when it has none.
# `body` is the fight end report.
def _client_clock(body):
    try:
        args = seri.unpack(body.get("pack_args", "")) or []
        return float(args[2]) if len(args) > 2 and args[2] is not None else None
    except Exception:
        return None


# The fight end behaviour of the door calls.
class FightEndCalls:
    # Scene call fight_end, second handler: notes the achievements that the end of the fight earns.
    def _scene_fight_end_2(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "fight_end":
            self._fight.achievement_notes._note_fight_end_achievements(body)

    # Scene call fight_end, third handler: a side story's machine takes the end of its fight, and the call goes no further.
    def _scene_fight_end_3(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "fight_end" and self._fight.stage_machine._ss_machine() is not None:
            try:
                self._fight.stage_machine._ss_machine().on_fight_end(body)
            except Exception as e:
                self._fight.log(f"[fs] side-story fight_end failed: {e}")
            method = call.method = None

    # Scene call fight_end, fourth handler: an independent stage reported as lost pushes the loss and stops the call.
    # A win goes on to the settlement.
    def _scene_fight_end_4(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "fight_end" and self._fight.current_point_id in stage_routes.INDEPENDENT:
            _in_args = _pack_args(body)
            if _in_args and _in_args[0] is False:
                self._fight.log("[fs] INDEPENDENT fight_end reported as a LOSS -- pushing gs2c_fight_end(is_win=False), no clear bookkeeping")
                try:
                    self._fight.push("gs2c_fight_end", {"is_win": False})
                except Exception as e:
                    self._fight.log(f"[fs] INDEPENDENT loss handling failed: {e}")
                self._fight._indep_fight_start_time = None
                self._fight._indep_paused_at = None
                method = call.method = None

    # Scene call fight_end, fifth handler: a lost Trial of Prophecy stage is finished as lost and the call stops.
    # A win goes on to the settlement.
    def _scene_fight_end_5(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "fight_end" and self._fight.current_point_id in stage_routes.TRIAL:
            _tr_args = _pack_args(body)
            if _tr_args and _tr_args[0] is False:
                self._fight.log("[fs] TRIAL fight_end reported as a LOSS -- pushing gs2c_fight_end(is_win=False), no clear bookkeeping")
                try:
                    gate_session = self._fight._gate_session()
                    if gate_session is not None:
                        gate_session.trial_of_prophecy.finish(self._fight.current_point_id, False)
                    self._fight.push("gs2c_fight_end", {"is_win": False})
                except Exception as e:
                    self._fight.log(f"[fs] TRIAL loss handling failed: {e}")
                self._fight._trial_fight_start_time = None
                method = call.method = None

    # Scene call fight_end, sixth handler: a lost weekly stage is finished as lost and the call stops.
    # A win goes on to the settlement.
    def _scene_fight_end_6(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "fight_end" and self._fight.current_point_id in stage_routes.WEEKLY:
            _wk_args = _pack_args(body)
            if _wk_args and _wk_args[0] is False:
                self._fight.log("[fs] WEEKLY fight_end reported as a LOSS -- pushing gs2c_fight_end(is_win=False), no clear bookkeeping")
                try:
                    gate_session = self._fight._gate_session()
                    if gate_session is not None:
                        gate_session.multiverse.stage_finished(self._fight.current_point_id, False)
                    self._fight.push("gs2c_fight_end", {"is_win": False})
                except Exception as e:
                    self._fight.log(f"[fs] WEEKLY loss handling failed: {e}")
                self._fight._weekly_fight_start_time = None
                method = call.method = None

    # Scene call fight_end, last handler: settles the end of the fight for the kind of stage that is played.
    # The room is passed, and the stage's clear is given to the gate that owns its mode.
    def _scene_fight_end_7(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "fight_end":
            try:
                self._fight.fight_end_seen = True
                self._end_room_cleared()
                self._end_ex_point(body)
                self._end_material(body)
                self._end_brute_force()
                self._end_curse_ring()
                self._end_buddy_teach()
                self._end_boss(body)
                self._end_stellar()
                self._end_librarian(body)
                self._end_weekly(body)
                self._end_independent()
                self._end_trial(body)
                self._end_buddy_tryout()
                self._end_push_fight_end()
                self._end_node_exits()
                self._end_open_exit_doors()
                self._end_navigator_effect()
            except Exception as e:
                self._fight.log(f"[fs] push gs2c_fight_end failed: {e}")

            self._fight.task_banner._push_battle_task_progress()

    # Marks the room as cleared for the account and passes it, unless it is a chapter 2 room that finishes later.
    # A chapter 3 room waits for its story to end first, and a maze room opens through its own push.
    def _end_room_cleared(self) -> None:
        if self._fight.current_floor_id is not None and self._fight.current_room_num is not None:
            _fe_lid = story_ch2.STORY.map_connect.get(
                self._fight.current_floor_id, {}).get(
                self._fight.current_room_num, {}).get("logic_num")
            if _fe_lid in story_ch2.PREMATURE_FINISH_ROOMS:
                self._fight.log(f"[fs] fight_end: room_id={_fe_lid} is a "
                         f"_CH2_PREMATURE_FINISH_HAZARD_ROOMS member -- "
                         f"NOT marking room_cleared/pushing "
                         f"room_pass_status (this report is a partial, "
                         f"mid-sequence wave-kill for this room, not its "
                         f"real completion; _handle_ch2_node_exit owns "
                         f"marking it done)")
            else:
                self._fight._cleared_rooms.add((self._fight.current_floor_id, self._fight.current_room_num))
                if self._fight.account_id:
                    state_store.mark_room_cleared(
                        self._fight.account_id, self._fight.current_floor_id, self._fight.current_room_num)
                    self._fight.run_audit._audit("room_cleared")
                    self._fight.run_audit._audit("fight_end", {"win": True})
                self._fight.scene_sync._push_clear_onenter_managed_walls()
                if (self._fight._ch3_node_id and self._fight._story_active
                        and self._fight._pending_ch3_shared_boundary_room is None
                        and self._fight._pending_node_exit is None):
                    self._fight._pending_ch3_shared_boundary_room = (
                        self._fight.current_floor_id, self._fight.current_room_num)
                    self._fight._pending_ch3_shared_boundary_defer_started = time.time()
                    self._fight.log(f"[fs] fight_end: ch3 room {self._fight.current_room_num} "
                             f"-- a story is active, deferring room_pass_status "
                             f"until on_story_end (safety cap "
                             f"{self._fight.NODE_EXIT_STORY_MAX_WAIT_SECONDS}s)")
                elif (self._fight._pending_node_exit is not None
                      and self._fight._pending_ch3_shared_boundary_room is None):
                    self._fight.log(f"[fs] fight_end: ch3 room {self._fight.current_room_num} "
                             f"-- real node-exit already deferred, not arming "
                             f"a shared-boundary push (settle flow owns it)")
                elif self._fight._pending_ch3_shared_boundary_room is not None:
                    self._fight.log(f"[fs] fight_end: ch3 room {self._fight.current_room_num} "
                             f"-- room_pass_status already deferred, not pushing")
                elif (self._fight.current_floor_id, self._fight.current_room_num) in maze_tables.ADDED_ROOMS:
                    self._fight.transitions._push_maze_room_open(self._fight.current_floor_id,
                                             self._fight.current_room_num)
                else:
                    self._fight.transitions._push_room_pass_status(1)

    # An EX stage's end: saves its clear time and tells the gate to refresh the chapter list and show the result.
    # `body` is the fight end report, whose time the clear time is read from.
    def _end_ex_point(self, body: dict) -> None:
        if (self._fight.current_point_id in stage_routes.EX
                and self._fight.account_id and self._fight._ex_fight_start_time is not None):
            try:
                elapsed, _src = self._fight.scene_state._hud_clear_time(body, self._fight._ex_fight_start_time)
                self._fight.log(f"[fs] EX clear time {elapsed:.0f}s via {_src}")
                state_store.mark_ex_point_progress(
                    self._fight.account_id, self._fight.current_point_id, elapsed)
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    gate_session.story_nodes.settle_openings()    # the EX clear may open chapter 2 or 3
                    gate_session.chapter_lists.refresh()
                    gate_session.progress.push_ex_result(
                        self._fight.current_point_id, elapsed)
                    self._fight.log(f"[fs] EX point {self._fight.current_point_id} cleared in "
                             f"{elapsed:.1f}s -- persisted + pushed chapter_list "
                             f"refresh + tower_progress result")
                else:
                    self._fight.log(f"[fs] EX point {self._fight.current_point_id} cleared in "
                             f"{elapsed:.1f}s -- persisted, but no live gate session "
                             f"to push a refresh")
            except Exception as e:
                self._fight.log(f"[fs] EX point completion bookkeeping failed "
                         f"(fight_end handling still proceeds): {e}")

    # A material stage's end: the gate settles it with the clear time, the damage record and the heroes that died.
    # `body` is the fight end report, which says whether the fight was won.
    def _end_material(self, body: dict) -> None:
        if (self._fight.current_point_id in material_data.STAGES
                and self._fight.account_id
                and self._fight._material_fight_start_time is not None):
            try:
                elapsed, _src = self._fight.scene_state._hud_clear_time(body, self._fight._material_fight_start_time)
                self._fight.log(f"[fs] MATERIAL clear time {elapsed:.0f}s via {_src}")
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    died = len(self._fight._died_hero_uuids)
                    _mat_args = _pack_args(body)
                    self._fight._material_fight_start_time = None
                    gate_session.materials.finish(
                        self._fight.current_point_id, elapsed,
                        damage_record=self._fight.combat._build_damage_record(),
                        died_hero_count=died,
                        won=not (_mat_args and _mat_args[0] is False))
                    self._fight.log(f"[fs] MATERIAL point {self._fight.current_point_id} cleared "
                             f"in {elapsed:.1f}s, {died} hero death(s) -- pushed "
                             f"tower_progress result")
                else:
                    self._fight.log(f"[fs] MATERIAL point {self._fight.current_point_id} cleared "
                             f"in {elapsed:.1f}s -- no live gate session to push "
                             f"the result")
            except Exception as e:
                self._fight.log(f"[fs] MATERIAL point completion bookkeeping failed "
                         f"(fight_end handling still proceeds): {e}")

    # The end of the last floor of a Brute Force run: sends the gate the progress of the whole run, once.
    def _end_brute_force(self) -> None:
        if self._fight.current_point_id in brute_data.STAGES:
            info = brute_data.STAGES[self._fight.current_point_id]
            n_floors = len(info["floors"])
            if (self._fight._infinite_floor_idx >= n_floors
                    and not self._fight._infinite_run_settled):
                try:
                    now = time.time()
                    run_elapsed = self._fight._infinite_time_base + int(
                        now - (self._fight._infinite_run_start_time or now))
                    floor_seconds = now - (self._fight._infinite_fight_start_time or now)
                    gate_session = self._fight._gate_session()
                    if gate_session is not None:
                        gate_session.brute_force.floor_progress(
                            floor_idx=n_floors, fight_time=run_elapsed,
                            floor_kills=self._fight.wave_kill_count,
                            floor_seconds=floor_seconds, run_end=True)
                        self._fight._infinite_run_settled = True
                        self._fight.log(f"[fs] INFINITE final floor {n_floors} fight_end "
                                 f"-- pushed final progress (elapsed={run_elapsed}s, "
                                 f"kills={self._fight.wave_kill_count})")
                except Exception as e:
                    self._fight.log(f"[fs] INFINITE final progress push failed "
                             f"(fight_end handling still proceeds): {e}")

    # A Tome of Fate card is cleared: counts its curse, queues its removal and, on the last card, sends the run's result.
    def _end_curse_ring(self) -> None:
        tome = self._fight.tome
        if not (self._fight.current_point_id in tome_data.STAGES
                and tome._curse_ring_live_cards
                and self._fight.current_room_num in tome._curse_ring_live_cards):
            return
        try:
            point = tome_data.STAGES[self._fight.current_point_id]
            floor_idx = max(1, min(tome._curse_ring_floor_idx, len(point["floors"])))
            cards = point["floor_cards"][floor_idx - 1]
            card = next((c for c in cards if c["id"] == self._fight.current_room_num), None)
            is_boss = self._queue_card_removal(cards, card)
            self._reward_card_clear(card)
            self._count_battle_card_week(card)
            if is_boss:
                self._clear_boss_card(point, floor_idx)
        except Exception as e:
            self._fight.log(f"[fs] CURSE_RING card-clear bookkeeping failed "
                     f"(fight_end handling still proceeds): {e}")

    # Counts the cleared card's curse, settles the debuffs and queues the card (and its partner) to be removed from the board.
    # `cards` are the floor's cards and `card` the cleared one, or None; answers whether it is a boss card.
    def _queue_card_removal(self, cards: list, card) -> bool:
        tome = self._fight.tome
        position = tome._curse_ring_live_cards.index(self._fight.current_room_num) + 1
        partner_id, partner_pos = tome._curse_ring_partner_of(
            self._fight.current_room_num, cards)
        pre_clear_debuffs = list(tome._curse_ring_debuffs)
        tome._curse_ring_push_debuffs = pre_clear_debuffs
        tome._curse_ring_value += (card["curse_value"] if card else 0)
        tome._curse_ring_settle_debuffs()
        tome._curse_ring_fight_round += 1
        is_boss = card is not None and card["type"] == 4
        remove_body = {
            "remove_pos": position, "boss_index": position if is_boss else 0,
            "round_cnt": 0,
        }
        if partner_pos is not None:
            remove_body["additional_remove_pos"] = partner_pos
        tome._curse_ring_pending_removal = {
            "card": self._fight.current_room_num, "pos": position,
            "partner_id": partner_id, "body": remove_body}
        self._fight.log(f"[fs] CURSE_RING card cleared: id={self._fight.current_room_num} "
                 f"remove_pos={position} curse_value={tome._curse_ring_value} "
                 f"fight_round={tome._curse_ring_fight_round} is_boss={is_boss}")
        return is_boss

    # Gives what clearing a card gives: task counts, Light Dust, the goblet revive, ability and ornament offers, then removes it.
    # `card` is the cleared card, or None when the room has no card row.
    def _reward_card_clear(self, card) -> None:
        tome = self._fight.tome
        if card is not None:
            tome._curse_task_count("room_pass")
            if not tome._curse_ring_fight_damaged:
                tome._curse_task_count("room_pass_no_damage")
        if card is not None and card.get("type") in tome_fight.CLEAR_LIGHT_DUST:
            tome._drop_light_dust(tome_fight.CLEAR_LIGHT_DUST[card["type"]])
        tome._blue_goblet_revive()
        if card is not None and card.get("ability"):
            tome._offer_card_ability(self._fight.current_room_num, card["ability"])
            for slot, ornament in tome._owned_buff_slots(44):
                if not ornament or int(ornament[0] or 0) <= 0:
                    continue
                for _ in range(int(ornament[0])):
                    tome._push_buff_ability_drop(card["ability"])
                tome._spend_ornament_use(slot)
        ornament_pool = tome_fight.CARD_ORNAMENTS.get(int(self._fight.current_room_num or 0))
        self._fight.log(f"[fs] CURSE_RING card {self._fight.current_room_num} ornament pool={ornament_pool}")
        if ornament_pool:
            tome._push_buff_ornament_drop(ornament_pool, card_id=int(self._fight.current_room_num or 0))
        tome._curse_ring_value_pending = True
        tome._curse_ring_finish_removal(self._fight.current_room_num)
        tome._curse_task_count("monster_died", self._fight.wave_kill_count)

    # Counts a cleared battle card (type 1) toward the weekly tasks of the Tome course; a failing count is logged.
    # `card` is the cleared card, or None.
    def _count_battle_card_week(self, card) -> None:
        if card is not None and card["type"] == 1:
            gate_session = self._fight._gate_session()
            if gate_session is not None:
                try:
                    gate_session.tome_course.count_week("battle_card_complete")
                except Exception as e:
                    self._fight.log(f"[fs] CURSE_RING week progress push failed: {e}")

    # A boss card is cleared: its floor counts as led, the stage may upgrade and, on the last floor, the run is finished once.
    # `point` is the stage and `floor_idx` the floor's place in it.
    def _clear_boss_card(self, point: dict, floor_idx: int) -> None:
        tome = self._fight.tome
        self._fight.log("[fs] CURSE_RING boss card cleared")
        tome._curse_ring_leaders_cleared.add(floor_idx)
        tome._curse_ring_check_stage_upgrade(floor_idx)
        if floor_idx >= len(point["floors"]) and not tome._curse_ring_run_settled:
            tome._curse_ring_run_settled = True
            self._finish_tome_run()
            if self._fight.account_id:
                try:
                    state_store.clear_curse_ring_active_run(self._fight.account_id)
                except Exception as e:
                    self._fight.log(f"[fs] clear_curse_ring_active_run failed: {e}")

    # Sends the gate the result of the run, with its build, and counts the run's achievements unless it was quick-started.
    # A failure is logged; with no live gate session nothing is sent.
    def _finish_tome_run(self) -> None:
        tome = self._fight.tome
        gate_session = self._fight._gate_session()
        if gate_session is None:
            return
        try:
            gate_session.tome_run.finish(
                self._fight.current_point_id,
                tome._curse_ring_fight_round,
                (self._fight.fight_team or {}).get("main_pos", 1),
                ability_count=len(tome._curse_ring_owned_abilities),
                ornament_count=sum(1 for o in tome._curse_ring_ornament_slots
                                   if o is not None),
                elapsed_seconds=(time.time() - tome._curse_quick_fight_start
                                 if tome._curse_quick_fight_start else None),
                damage_record=(self._fight.combat._build_damage_record()
                               if tome._curse_quick_seeded else None),
                build=self._tome_run_build(gate_session))
            if not tome._curse_quick_seeded:
                tome._curse_note_run_clear_achievements()
            self._fight.log(f"[fs] CURSE_RING run complete: "
                     f"point_id={self._fight.current_point_id} "
                     f"fight_round={tome._curse_ring_fight_round}")
        except Exception as e:
            self._fight.log(f"[fs] CURSE_RING push_curse_result failed: {e}")

    # The build shown with a finished run: ornaments, abilities, school, Lost Value, debuffs, the heroes' hit points and the Light Dust held.
    # `gate_session` is the gate that holds the run's school.
    def _tome_run_build(self, gate_session: "GateSession") -> dict:
        tome = self._fight.tome
        return {
            "ornaments": [o for o in tome._curse_ring_ornament_slots
                          if o is not None],
            "abilities": [{"id": a, "level": g} for a, g
                          in tome._curse_ring_owned_abilities.items()],
            "sect": gate_session.tome_run.state.school,
            "lost_value": int(tome._curse_ring_value or 0),
            "debuffs": [int(d) for d in tome._curse_ring_debuffs],
            "light_dust": int(tome._light_dust()),
            "hero_hp": {str(self._fight._hero_uuid_to_buddy_id[u]): hp
                        for u, hp in self._fight._hero_hp.items()
                        if u in self._fight._hero_uuid_to_buddy_id}}

    # A character tutorial floor is cleared: tells the gate once per floor.
    def _end_buddy_teach(self) -> None:
        if (self._fight.current_point_id in tutorial_data.STAGES
                and self._fight._buddy_teach_floor_idx not in self._buddy_teach_floors_pushed):
            try:
                _bt = tutorial_data.STAGES[self._fight.current_point_id]
                _bt_n = len(_bt["floors"])
                self._buddy_teach_floors_pushed.add(self._fight._buddy_teach_floor_idx)
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    gate_session.tutorial.floor_cleared(
                        self._fight.current_point_id, self._fight._buddy_teach_floor_idx)
                self._fight._buddy_teach_floor_idx = min(
                    self._fight._buddy_teach_floor_idx + 1, _bt_n)
            except Exception as e:
                self._fight.log(f"[fs] BUDDY_TEACH floor bookkeeping failed "
                         f"(fight_end handling still proceeds): {e}")

    # A boss challenge's end: the gate settles it with the clear time and the damage record, as won or lost.
    # `body` is the fight end report.
    def _end_boss(self, body: dict) -> None:
        if (self._fight.current_point_id in boss_data.STAGES
                and self._fight._boss_fight_start_time is not None):
            try:
                elapsed, _src = self._fight.scene_state._hud_clear_time(body, self._fight._boss_fight_start_time)
                self._fight.log(f"[fs] BOSS clear time {elapsed:.0f}s via {_src}")
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    from features.coop import war as coop_war
                    gate_session.bosses.finish(
                        self._fight.current_point_id, elapsed,
                        damage_record=self._fight.combat._build_damage_record(),
                        won=coop_war.fight_end_won(body))
                self._fight._boss_fight_start_time = None
                self._fight._hud_stop_use_time = None
            except Exception as e:
                self._fight.log(f"[fs] BOSS result bookkeeping failed "
                         f"(fight_end handling still proceeds): {e}")

    # A version event stage's end: tells the gate that the stage is won.
    def _end_stellar(self) -> None:
        if (self._fight.current_point_id in stellar_data.STAGES
                and self._fight._version_episode_fight_start_time is not None):
            try:
                elapsed = time.time() - self._fight._version_episode_fight_start_time
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    gate_session.stellar.stage_won(
                        self._fight.current_point_id, elapsed,
                        damage_record=self._fight.combat._build_damage_record())
                self._fight._version_episode_fight_start_time = None
            except Exception as e:
                self._fight.log(f"[fs] VERSION_EPISODE result bookkeeping failed "
                         f"(fight_end handling still proceeds): {e}")

    # A Head Librarian stage's end: the gate settles it with the clear time and the conditions that were met.
    # `body` is the fight end report.
    def _end_librarian(self, body: dict) -> None:
        if (self._fight.current_point_id in librarian_data.STAGES
                and getattr(self._fight, "_linear_fight_start_time", None) is not None):
            try:
                elapsed, _src = self._fight.scene_state._hud_clear_time(body, self._fight._linear_fight_start_time)
                self._fight.log(f"[fs] LINEAR clear time {elapsed:.0f}s via {_src}")
                _top = sorted(self._fight._linear_magic_hist.items(),
                              key=lambda kv: -kv[1])[:15]
                self._fight.log(f"[fs] LINEAR magic_start histogram "
                         f"(point={self._fight.current_point_id}): {_top}")
                self._fight.log(f"[fs] LINEAR condition progress "
                         f"(697 feed): {self._fight._linear_condition_progress}")
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    gate_session.librarian.finish(
                        self._fight.current_point_id,
                        elapsed_seconds=elapsed,
                        died_hero_count=len(self._fight._died_hero_uuids),
                        blow_count=self._fight._linear_blow_count,
                        condition_progress=dict(self._fight._linear_condition_progress),
                        damage_record=self._fight.combat._build_damage_record())
                self._fight._linear_fight_start_time = None
            except Exception as e:
                self._fight.log(f"[fs] LINEAR result bookkeeping failed "
                         f"(fight_end handling still proceeds): {e}")

    # A weekly stage's end: works out the clear time from the wave clocks and gives the gate the result.
    # `body` is the fight end report.
    def _end_weekly(self, body: dict) -> None:
        if (self._fight.current_point_id in stage_routes.WEEKLY
                and self._fight._weekly_fight_start_time is not None):
            try:
                _now = time.time()
                _use = _client_clock(body)
                _wall_wave = _now - (self._fight._weekly_wave_start or self._fight._weekly_fight_start_time)
                _est = None
                if self._fight._weekly_ct_start is not None:
                    _end = self._fight._weekly_last_kill if (self._fight._weekly_last_kill and self._fight._weekly_last_kill >= self._fight._weekly_ct_start) else _now
                    _paused = self._fight._weekly_pause_total + ((_end - self._fight._weekly_pause_since) if self._fight._weekly_pause_since else 0.0)
                    _est = float(int(max(0.0, _end - self._fight._weekly_ct_start - _paused)))
                if _use is not None and _use > 0 and self._fight._weekly_ct_start is not None:
                    elapsed, _how = float(int(_use)), "HUD counter (client report)"
                elif _est is not None:
                    elapsed, _how = _est, "estimate from the countdown reports"
                else:
                    elapsed, _how = float(int(_wall_wave)), "wall clock"
                self._fight.log(f"[fs] WEEKLY clear time {elapsed:.0f}s via {_how} (client value {_use}, estimate {_est}, paused {self._fight._weekly_pause_total:.1f}s, "
                         f"since first wave {_wall_wave:.1f}s, since scene_ready {_now - self._fight._weekly_fight_start_time:.1f}s)")
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    gate_session.multiverse.stage_finished(
                        self._fight.current_point_id, True,
                        elapsed_seconds=elapsed,
                        damage_record=self._fight.combat._build_damage_record(),
                        died_hero_count=len(self._fight._died_hero_uuids),
                        hp_ratio=self._fight.combat._weekly_hp_ratio())
                self._fight._weekly_fight_start_time = None
            except Exception as e:
                self._fight.log(f"[fs] WEEKLY result bookkeeping failed "
                         f"(fight_end handling still proceeds): {e}")

    # An independent stage's end: the gate that owns its mode is told that the stage ended.
    def _end_independent(self) -> None:
        if (self._fight.current_point_id in stage_routes.INDEPENDENT
                and self._fight._indep_fight_start_time is not None):
            try:
                elapsed = self._fight.scene_state._indep_elapsed()
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    gate_session.stage_results.own_stage_ended(
                        self._fight.current_point_id, True,
                        elapsed_seconds=elapsed,
                        damage_record=self._fight.combat._build_damage_record(),
                        died_hero_count=len(self._fight._died_hero_uuids),
                        blow_count=self._fight._linear_blow_count,
                        condition_progress=dict(self._fight._linear_condition_progress))
                self._fight._indep_fight_start_time = None
                self._fight._indep_paused_at = None
            except Exception as e:
                self._fight.log(f"[fs] INDEPENDENT result bookkeeping failed "
                         f"(fight_end handling still proceeds): {e}")

    # A Trial of Prophecy stage's end: works out the clear time and gives the gate the result.
    # `body` is the fight end report.
    def _end_trial(self, body: dict) -> None:
        if (self._fight.current_point_id in stage_routes.TRIAL
                and self._fight._trial_fight_start_time is not None):
            try:
                _now = time.time()
                _use = _client_clock(body)
                _wall = _now - (self._fight._trial_wave_start or self._fight._trial_fight_start_time)
                if _use is not None and _use > 0:
                    elapsed, _how = float(int(_use)), "client fight clock (fight_end report)"
                else:
                    elapsed, _how = float(int(_wall)), "wall clock"
                self._fight.log(f"[fs] TRIAL clear time {elapsed:.0f}s via {_how} (client value {_use}, since first wave {_wall:.1f}s, "
                         f"since scene_ready {_now - self._fight._trial_fight_start_time:.1f}s)")
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    gate_session.trial_of_prophecy.finish(self._fight.current_point_id, True, StageResult(
                        elapsed, self._fight.combat._build_damage_record(), len(self._fight._died_hero_uuids), 0, None))
                self._fight._trial_fight_start_time = None
            except Exception as e:
                self._fight.log(f"[fs] TRIAL result bookkeeping failed "
                         f"(fight_end handling still proceeds): {e}")

    # A character trial stage's end: the gate is told that the trial is passed.
    def _end_buddy_tryout(self) -> None:
        if (self._fight.current_point_id in stage_routes.BUDDY_TRYOUT
                and self._fight._buddy_tryout_fight_start_time is not None):
            try:
                elapsed = time.time() - self._fight._buddy_tryout_fight_start_time
                gate_session = self._fight._gate_session()
                if gate_session is not None:
                    gate_session.stage_results.tryout_passed(
                        self._fight.current_point_id, elapsed,
                        damage_record=self._fight.combat._build_damage_record())
                self._fight._buddy_tryout_fight_start_time = None
            except Exception as e:
                self._fight.log(f"[fs] BUDDY_TRYOUT result bookkeeping failed "
                         f"(fight_end handling still proceeds): {e}")

    # Tells the game that the fight ended, except in a maze sub-room, which opens its exit doors instead.
    def _end_push_fight_end(self) -> None:
        _is_native_maze_subroom = (
            (self._fight.current_floor_id, self._fight.current_room_num) in maze_tables.ADDED_ROOMS)
        if _is_native_maze_subroom:
            self._fight.log("[fs] fight_end in native maze sub-room "
                     f"({self._fight.current_floor_id}, {self._fight.current_room_num}) "
                     "-- WITHHOLDING gs2c_fight_end (would flip "
                     "is_pass_room true -> break exit-TP creation); "
                     "exit opened via refresh_roominfo + create_tp instead")
            self._fight.transitions._push_create_room_tp_points()
        else:
            self._fight.push("gs2c_fight_end", {"is_win": True})
            self._fight.log("[fs] pushed gs2c_fight_end (is_win=True) in response to "
                     "client's fight_end report")

    # Settles the chapter node that this room's fight end exits, and checks the event tasks the room completes.
    def _end_node_exits(self) -> None:
        if self._fight.current_floor_id is not None and self._fight.current_room_num is not None:
            try:
                if self._fight._ch2_node_id:
                    ch2_exit = chapter_nodes.CHAPTER2.exit_on_fight_end.get(
                        (self._fight.current_floor_id, self._fight.current_room_num))
                    if ch2_exit and self._fight.account_id:
                        self._fight.node_exits._handle_ch2_node_exit(ch2_exit)
                elif self._fight._ch3_node_id:
                    ch3_exit = chapter_nodes.CHAPTER3.exit_on_fight_end.get(
                        (self._fight.current_floor_id, self._fight.current_room_num))
                    if ch3_exit and self._fight.account_id:
                        self._fight.node_exits._handle_ch3_node_exit(ch3_exit)
                else:
                    node_exit = chapter_nodes.NODE_EXIT_ON_FIGHT_END.get(
                        (self._fight.current_floor_id, self._fight.current_room_num))
                    if (node_exit and self._fight.account_id
                            and node_exit["node_id"] not in chapter_nodes.NODE_SETTLE_ON_TP_NODE_IDS):
                        self._fight.node_exits._handle_node_exit_bookkeeping(
                            {**node_exit, "via": "fight_end_table"})
            except Exception as e:
                self._fight.log(f"[fs] NODE_EXIT_ON_FIGHT_END bookkeeping failed "
                         f"(fight_end handling still proceeds): {e}")
            try:
                room_data = fight_rooms.MAP_CONNECT.get(
                    self._fight.current_floor_id, {}).get(self._fight.current_room_num)
                if room_data:
                    self._fight.task_banner._check_event_task_completion(
                        "fight_end", room_logic_num=room_data["logic_num"])
            except Exception as e:
                self._fight.log(f"[fs] event-based task completion check failed "
                         f"(fight_end handling still proceeds): {e}")

    # Creates the exit doors of the room, unless a node exit or a story still holds them back.
    def _end_open_exit_doors(self) -> None:
        _ch3_exits_to_menu = bool(
            self._fight._ch3_node_id
            and story_ch3.STORY.gap_after.get(self._fight._ch3_node_id))
        if (self._fight._pending_ch3_shared_boundary_room is None
                and self._fight._pending_node_exit is None
                and not _ch3_exits_to_menu):
            self._fight.transitions._push_create_room_tp_points()

    # Lights the navigator at the door of the first tutorial room when its task is the one that sends the player there.
    def _end_navigator_effect(self) -> None:
        if (self._fight.current_task_id == 101102
                and self._fight.current_floor_id == 1011
                and self._fight.current_room_num == 2):
            self._fight.transitions._push_navigator_effect("tp4", is_open=True)
