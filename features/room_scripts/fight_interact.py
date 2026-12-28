# Talking to an NPC in a fight: the NPC's module runs, a riddle is judged and the NPC is marked as talked to.

from typing import Optional
from features.fight_rooms import data as fight_rooms
from features.room_scripts import data as script_settings
from features.room_scripts import kinds as room_kinds
from core import seri
from features.tome_of_fate import data as tome_data
from core.router import Request


# The NPC interaction behaviour of the heartbeat.
class NpcInteract:
    # Answers the player talking to an NPC (`id` in the request): tells the machines and finish conditions first.
    # A picked drop may complete the NPC's rewards, then the NPC is acted on by its kind: a module runs or it is marked talked to.
    # A repeat press on an NPC already talked to is dropped before all of that, and not answered.
    def _on_interact_with_npc(self, request: Request):
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        npc_id = body.get("id") if body else None
        try:
            decoded_args = seri.unpack(body.get("pack_args", "")) if body else None
        except Exception as e:
            decoded_args = None
            self._fight.log(f"[fs] c2gs_interact_with_npc pack_args decode failed: {e}")
        self._fight.log(f"[fs] c2gs_interact_with_npc id={npc_id!r} pack_args_decoded="
                 f"{decoded_args!r} room_num={self._fight.current_room_num}")
        if self._is_repeat_press(decoded_args, npc_id):
            self._fight.log(f"[fs] c2gs_interact_with_npc: NPC {npc_id} already talked to -- repeat press "
                     f"ignored, no answer so the client does not run its interaction end again")
            return None
        self._interact_offer_segments()
        self._interact_side_story(decoded_args, npc_id)
        self._interact_finish_condition(npc_id)
        if session_id is not None:
            self._fight.send_reply("c2gs_interact_with_npc", session_id, {"errcode": 0}, proto_id)
        self._interact_pick_drop(decoded_args, npc_id)
        return self._interact_by_kind(decoded_args, npc_id)

    # Whether the talk to NPC `npc_id` is a second press of the interact key: an ordinary NPC (not an exhibition, chain or repeatable one)
    # that was already talked to, and a talk with nothing chosen (`decoded_args` empty).
    # The client sends one request per press and runs the interaction end for every answer, so a double press on Android and PC
    # would run the room's scene event twice (the room transform of chapter 3 node 3 among them).
    def _is_repeat_press(self, decoded_args: Optional[tuple], npc_id: Optional[int]) -> bool:
        if npc_id is None or decoded_args:
            return False
        if (self._fight.current_floor_id, self._fight.current_room_num, int(npc_id)) not in self._fight._interacted_npc_ids:
            return False
        if npc_id in self._fight._exhibition_npc_event_names:
            return False
        return (not self._fight.scene_sync._func_npc_end_module(int(npc_id))
                and not self._fight.scene_sync._is_repeatable_func_npc(int(npc_id)))

    # Offers the Tome of Fate segments when the lobby NPC is talked to.
    def _interact_offer_segments(self) -> None:
        if (self._fight.current_point_id in tome_data.STAGES
                and self._fight.current_room_num == 0):
            _gs = self._fight._gate_session()
            if _gs is not None:
                try:
                    _gs.tome_run.maybe_offer_segments()
                except Exception as e:
                    self._fight.log(f"[fs] CURSE_RING segment drop push failed: {e}")

    # Tells the side story machine that NPC `npc_id` was talked to, with the `decoded_args` of the report.
    def _interact_side_story(self, decoded_args: Optional[tuple], npc_id: Optional[int]) -> None:
        _ssm_i = self._fight.stage_machine._ss_machine()
        if _ssm_i is not None and npc_id is not None:
            try:
                _ssm_i.on_npc_interact(int(npc_id), decoded_args)
            except Exception as e:
                self._fight.log(f"[fs] side-story collectible grant failed: {e}")

    # Meets the finish condition of using NPC `npc_id`.
    def _interact_finish_condition(self, npc_id: Optional[int]) -> None:
        if npc_id is not None:
            try:
                self._fight.scene_state._finish_event(fight_rooms.FINISH_USE_NPC, int(npc_id))
            except Exception as e:
                self._fight.log(f"[fs] derived finish-condition check failed "
                         f"(c2gs_interact_with_npc handling still proceeds): {e}")

    # A dropped item of NPC `npc_id` was picked (`decoded_args` has its uuid): the last one asks the scene for the reward.
    def _interact_pick_drop(self, decoded_args: Optional[tuple], npc_id: Optional[int]) -> None:
        if (npc_id is not None and isinstance(decoded_args, (list, tuple))
                and decoded_args and isinstance(decoded_args[0], dict)
                and decoded_args[0].get("action") == 2):
            _key = (self._fight.current_floor_id, self._fight.current_room_num, int(npc_id))
            _uuid = decoded_args[0].get("uuid")
            _remaining = self._fight._func_npc_drop_uuids.get(_key)
            if _remaining is not None and _uuid is not None:
                try:
                    _remaining.discard(int(_uuid))
                except (TypeError, ValueError):
                    self._fight.log(f"[fs] PICK_DROP uuid not int-like: {decoded_args[0]!r}")
                if not _remaining:
                    del self._fight._func_npc_drop_uuids[_key]
                    try:
                        self._fight.push("gs2c_call_scene", {
                            "method": "on_pick_func_npc_all_reward",
                            "pack_args": seri.pack(int(npc_id)),
                            })
                        self._fight.log(f"[fs] pushed gs2c_call_scene on_pick_func_npc_"
                                 f"all_reward (npc_id={npc_id}) -- last drop uuid "
                                 f"picked")
                    except Exception as e:
                        self._fight.log(f"[fs] push on_pick_func_npc_all_reward "
                                 f"(npc_id={npc_id}) failed: {e}")
                else:
                    self._fight.log(f"[fs] PICK_DROP npc_id={npc_id} uuid={_uuid!r} -- "
                             f"{len(_remaining)} drop uuid(s) still unpicked, "
                             f"no pick-all push yet")

    # Acts on the kind of NPC `npc_id`: an exhibition NPC runs its module, any other is judged and marked.
    # `decoded_args` has what the player chose.
    def _interact_by_kind(self, decoded_args: Optional[tuple], npc_id: Optional[int]):
        event_name = self._fight._exhibition_npc_event_names.get(npc_id)
        if event_name:
            _os = (npc_id in self._fight._exhibition_npc_oneshot)
            self._fight.log(f"[fs] c2gs_interact_with_npc: exhibition NPC {npc_id} "
                     f"-> run_func_module({event_name!r})"
                     f"{' (is_remove NPC)' if _os else ''}")
            self._fight.scene_sync._push_run_func_module(event_name)
            if _os and npc_id not in self._fight._exhibition_npc_fired:
                self._fight._exhibition_npc_fired.add(npc_id)
                self._fight.scene_sync._push_remove_functional_npc(npc_id)
        else:
            return self._interact_other_npc(decoded_args, npc_id)

    # Acts on an NPC that is not an exhibition NPC: a chain NPC judges the answer, any other is marked as talked to.
    # `npc_id` is the NPC and `decoded_args` what the player chose.
    def _interact_other_npc(self, decoded_args: Optional[tuple], npc_id: Optional[int]) -> None:
        chain_end = (self._fight.scene_sync._func_npc_end_module(int(npc_id))
                     if npc_id is not None else None)
        if chain_end:
            self._answer_chain_npc(decoded_args, npc_id, chain_end)
            return
        if npc_id is not None:
            self._mark_npc_talked(npc_id)

    # Judges the answer given to a chain NPC: a wrong riddle answer leaves the NPC for a retry.
    # A right one removes the NPC and runs its modules, and its chest comes with the last quiz.
    # `chain_end` is the module that ends the chain.
    def _answer_chain_npc(self, decoded_args, npc_id, chain_end) -> None:
        correct = script_settings.RIDDLE_ANSWERS.get(int(npc_id))
        picked = None
        if (isinstance(decoded_args, (list, tuple)) and decoded_args
                and isinstance(decoded_args[0], dict)):
            picked = decoded_args[0].get("option_index")
        if correct is not None and picked is not None and int(picked) != correct:
            self._fight.log(f"[fs] c2gs_interact_with_npc: NPC {npc_id} riddle -- "
                     f"WRONG answer (picked {picked}, correct {correct}) -- "
                     f"NOT advancing, NPC stays for retry")
            return
        self._fight.log(f"[fs] c2gs_interact_with_npc: NPC {npc_id} is a "
                 f"FUNC_MODULE chain NPC -- correct answer "
                 f"(picked {picked}, correct {correct}) -> remove it "
                 f"+ run_func_module({chain_end!r}); NOT marking consumed")
        self._fight.scene_sync._push_remove_functional_npc(int(npc_id))
        self._fight.scene_sync._push_run_func_module(chain_end)
        post_module = self._fight.scene_sync._func_npc_post_module(int(npc_id))
        if post_module:
            self._fight.log(f"[fs] c2gs_interact_with_npc: correct answer -- "
                     f"also run_func_module({post_module!r}) (chests / barrier)")
            self._fight.scene_sync._push_run_func_module(post_module)
        self._give_quiz_chest(npc_id)

    # Gives the chest of the last quiz of a chain and removes the standing quiz-giver, when the NPC ends a quiz.
    def _give_quiz_chest(self, npc_id) -> None:
        terminal = self._fight.scene_sync._func_npc_terminal_chest(int(npc_id))
        if terminal:
            giver = terminal.get("prop_npc_id")
            if giver:
                self._fight.log(f"[fs] c2gs_interact_with_npc: quiz complete -- "
                         f"removing standing quiz-giver NPC {giver}")
                self._fight.scene_sync._push_remove_functional_npc(int(giver))
            self._fight.scene_sync._push_guide_chest(terminal.get("chest_id"),
                                   terminal.get("pos_key") or "NPC1")

    # Whether talking to the NPC does anything now: the room has a branch that fires, and a gating variable is set.
    def _npc_would_act(self, npc_id: int) -> bool:
        acts = self._fight.scene_state._interact_would_do_something(int(npc_id))
        gate_var = fight_rooms.GATED_NPCS.get(
            (self._fight.current_floor_id, self._fight.current_room_num, int(npc_id)))
        if gate_var is not None:
            is_open = (bool(self._fight.tower_sync_vars.get(gate_var))
                       or bool((self._fight.room_sync_vars.get(
                           (self._fight.current_floor_id, self._fight.current_room_num)) or {}
                       ).get(gate_var)))
            acts = acts and is_open
        return acts

    # Marks an ordinary NPC as talked to, unless nothing would happen or it can be used again; both are logged.
    def _mark_npc_talked(self, npc_id: int) -> None:
        if not self._npc_would_act(npc_id):
            self._fight.log(f"[fs] c2gs_interact_with_npc: NPC {npc_id} -- no real "
                     f"action branch fires for current var state (gated / "
                     f"negative branch only) -- NOT marking consumed")
        elif self._fight.scene_sync._is_repeatable_func_npc(int(npc_id)):
            self._fight.log(f"[fs] c2gs_interact_with_npc: NPC {npc_id} is a "
                     f"repeatable interactable -- not marking consumed")
            self._fight.run_audit._audit("npc_interact", {"npc_id": int(npc_id)})
            self._fight.run_audit._audit_event_fired(room_kinds.Event.FINISH_INTERACT_NPC,
                                    npc_id=int(npc_id))
        else:
            self._fight.scene_sync._push_update_functional_npc_interaction_status(npc_id, True)
            self._fight._interacted_npc_ids.add(
                (self._fight.current_floor_id, self._fight.current_room_num, int(npc_id)))
            self._fight.run_audit._audit("npc_interact", {"npc_id": int(npc_id)})
            self._fight.run_audit._audit_event_fired(room_kinds.Event.FINISH_INTERACT_NPC,
                                    npc_id=int(npc_id))
            if (self._fight.tome._curse_recast_pending
                    and self._fight.current_point_id in tome_data.STAGES):
                self._recast_curse_magics(npc_id)

    # Casts the magics a Tome lobby was waiting to restore, as the player has now talked to the lobby NPC `npc_id`.
    def _recast_curse_magics(self, npc_id: int) -> None:
        self._fight.tome._curse_recast_pending = False
        self._fight.tome._curse_recast_due_at = None
        self._fight.tome._curse_refresh_ultimate()
        self._fight.log(f"[fs] CURSE_RING lobby NPC {npc_id} interacted: casting the restored magics now")
        try:
            self._fight.tome._curse_recast_magics()
        except Exception as e:
            self._fight.log(f"[fs] CURSE_RING magic re-cast failed: {e}")
