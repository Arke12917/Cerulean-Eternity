# The scene calls that report on the stage: cleared waves, training damage, completed tasks and chests.

from features.fight_rooms import data as fight_rooms
import state_store
from core import seri
from core.scene_router import STOP
from core.scene_router import SceneCall


# The stage report behaviour of the door scene calls.
class StageCalls:
    # Scene call wave_monster_all_killed: counts a cleared wave; the last wave of the room credits its monsters and finishes it.
    def _scene_wave_monster_all_killed(self, call: SceneCall) -> None:
        method = call.method
        if method == "wave_monster_all_killed":
            self._fight.wave_kill_count += 1
            self._fight.run_audit._audit("wave_kill", {"count": self._fight.wave_kill_count})
            if self._fight.current_floor_id is not None and self._fight.current_room_num is not None:
                self._fight._replay_wave_kills[
                    (self._fight.current_floor_id, self._fight.current_room_num)] = self._fight.wave_kill_count
            self._fight.log(f"[fs] wave_kill_count now {self._fight.wave_kill_count}")
            _expected = self._fight.transitions._room_expected_wave_kills()
            if self._fight.wave_kill_count >= _expected:
                if self._fight.wave_kill_count == _expected:
                    self._fight.scene_state._credit_room_monsters()
                try:
                    self._fight.scene_state._finish_event(fight_rooms.FINISH_KILL_ALL)
                except Exception as e:
                    self._fight.log(f"[fs] derived finish-condition check failed "
                             f"(wave_monster_all_killed handling still proceeds): {e}")
                self._fight.scene_sync._record_wave_clear_func_modules()
            else:
                self._fight.log(f"[fs] wave_monster_all_killed {self._fight.wave_kill_count}/"
                         f"{_expected} -- not the room's final wave, "
                         f"KILLALL_MONSTER condition not yet satisfied")

    # Scene call training_anomaly_damage: adds the anomaly damage the dummy took to the training room's tally.
    def _scene_training_anomaly_damage(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "training_anomaly_damage":
            try:
                _a = seri.unpack(body.get("pack_args", ""))
                if self._fight.training._is_training_fight() and len(_a) >= 3 and _a[2] > 0:
                    self._fight.training._train_add(_a[0], float(_a[2]), element=int(_a[1]))
                    if self._fight._train["anom_logged"] < 8:
                        self._fight._train["anom_logged"] += 1
                        self._fight.log(f"[fs] training anomaly damage #{self._fight._train['anom_logged']}: atk={_a[0]} (hero buddy {self._fight._hero_uuid_to_buddy_id.get(_a[0])}) element={_a[1]} damage={_a[2]:.1f}")
                    self._fight.training._train_flush()
            except Exception as e:
                self._fight.log(f"[fs] training_anomaly_damage failed: {e}")

    # Scene call complete_task: tells the battle task banner that the scene completed a task.
    def _scene_complete_task(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "complete_task":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                self._fight.log(f"[fs] complete_task REAL pack_args decoded: {decoded_args}")
                reported_task_id = decoded_args[0] if decoded_args else None
                if reported_task_id is not None:
                    self._fight.task_banner._handle_complete_task_report(int(reported_task_id))
                else:
                    self._fight.log(f"[fs] complete_task decoded pack_args has no task_id: "
                             f"{decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] complete_task pack_args decode failed: {e}")

    # Scene call add_battle_episode_box: echoes the stage chest the scene places back to the game, unless it is already opened.
    def _scene_add_battle_episode_box(self, call: SceneCall) -> None:
        method = call.method
        body = call.request.body
        if method == "add_battle_episode_box":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                self._fight.log(f"[fs] add_battle_episode_box REAL pack_args decoded: {decoded_args}")
                _cbox = decoded_args[0] if decoded_args and isinstance(decoded_args[0], dict) else None
                if _cbox and _cbox.get("id") is not None:
                    _echo = {
                        "id": _cbox.get("id"),
                        "pos_key": _cbox.get("pos_key"),
                        "rotation": _cbox.get("rotation"),
                        "is_play_effect_and_audio": bool(_cbox.get("is_play_effect_and_audio", True)),
                        "status": (self._fight.BATTLE_EPISODE_BOX_STATE_OPEN_INTERACTIVE
                                   if _cbox.get("is_can_open") else 1),
                        "custom_event_name": _cbox.get("custom_event_name"),
                    }
                    self._fight.run_audit._audit("chest_placed", {"id": _echo["id"]})
                    _already = (set(state_store.get_opened_box_ids(self._fight.account_id))
                                if self._fight.account_id else set())
                    if _echo["id"] in _already:
                        self._fight.log(f"[fs] add_battle_episode_box: chest {_echo['id']} already "
                                 f"opened -- not re-pushing")
                    else:
                        self._fight.push("gs2c_call_scene", {
                            "method": "add_episode_box",
                            "pack_args": seri.pack(_echo),
                            })
                        self._fight.log(f"[fs] add_battle_episode_box -> echoed gs2c_call_scene "
                                 f"add_episode_box (id={_echo['id']}, pos_key="
                                 f"{_echo['pos_key']}, status={_echo['status']})")
                else:
                    self._fight.log(f"[fs] add_battle_episode_box decoded pack_args missing "
                             f"chest body/id: {decoded_args}")
            except Exception as e:
                self._fight.log(f"[fs] add_battle_episode_box pack_args decode failed: {e}")

    # Scene call change_battle_episode_box_status: unlocks or locks a stage chest in the scene and the account.
    # A chest that is already opened is left alone; no other handler sees this call.
    def _scene_change_battle_episode_box_status(self, call: SceneCall):
        method = call.method
        body = call.request.body
        if method == "change_battle_episode_box_status":
            try:
                decoded_args = seri.unpack(body.get("pack_args", ""))
                _sb = decoded_args[0] if decoded_args and isinstance(decoded_args[0], dict) else None
                _bid = _sb.get("id") if _sb else None
                _open = bool(_sb.get("is_can_open")) if _sb else False
                self._fight.log(f"[fs] change_battle_episode_box_status id={_bid} "
                         f"is_can_open={_open}")
                if _bid is not None:
                    _opened = (set(state_store.get_opened_box_ids(self._fight.account_id))
                               if self._fight.account_id else set())
                    if int(_bid) in _opened:
                        self._fight.log(f"[fs] change_battle_episode_box_status: chest "
                                 f"{_bid} already opened -- ignoring")
                    else:
                        self._fight.scene_state._push_episode_box_state(int(_bid), _open)
                        if self._fight.account_id:
                            if _open:
                                self._fight._unlocked_boxes.add(int(_bid))
                                state_store.mark_box_unlocked(self._fight.account_id, int(_bid))
                            else:
                                self._fight._unlocked_boxes.discard(int(_bid))
                                state_store.unmark_box_unlocked(self._fight.account_id, int(_bid))
            except Exception as e:
                self._fight.log(f"[fs] change_battle_episode_box_status decode failed: {e}")
            return STOP
