# Leaving a fight: the player quits the scene or the chapter and the runs it left are settled.

import state_store
from core.router import Request


# The leaving behaviour of the client messages.
class LeaveScene:
    # Answers the player quitting the scene: tells the co-op lobby, removes the units left behind, and settles the stage run.
    # A run that can be resumed is kept, any other stage run is dropped.
    def _on_quit_scene(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        try:
            from features.coop import war as coop_war
            coop_war.on_fight_closed(self._fight)
        except Exception as e:
            self._fight.log(f"[coop] on_fight_closed failed: {e}")
        if session_id is not None:
            self._fight.send_reply("c2gs_quit_scene", session_id, {"errcode": 0}, proto_id)
        self._fight.log("[fs] answered c2gs_quit_scene")
        try:
            self._fight.scene_sync._flush_leaked_npcs("quit_scene")
        except Exception as e:
            self._fight.log(f"[fs] leaked-NPC flush at quit_scene failed: {e}")
        if self._fight.current_point_id is not None:
            try:
                gate_session = self._fight._gate_session()
                if gate_session is not None and self._fight.tome._curse_run_resumable():
                    gate_session.tome_run.keep_on_quit()
                elif gate_session is not None and self._fight.scene_state._infinite_run_resumable():
                    gate_session.brute_force.keep_on_quit()
                elif gate_session is not None:
                    gate_session.exits.drop_stage_run()
                else:
                    self._fight.log(f"[fs] WARNING: quit_scene point-mode cleanup "
                             f"for point_id={self._fight.current_point_id} -- no live "
                             f"gate session, active_run DROPPED (not cleared)")
            except Exception as e:
                self._fight.log(f"[fs] quit_scene point-mode cleanup failed: {e}")
        return

    # Answers the player leaving the chapter: clears the tower progress on the game and ends the run's resume pointer.
    # A chapter run keeps its saved progress and audit log, any other keeps nothing.
    def _on_chapter_quit(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        if session_id is not None:
            self._fight.send_reply("c2gs_chapter_quit", session_id, {"err_code": 0}, proto_id)
        self._fight.log(f"[fs] answered c2gs_chapter_quit is_player_exit={body.get('is_player_exit')}")
        if self._fight.account_id:
            gate_session = self._fight._gate_session()
            if gate_session is not None:
                gate_session.progress.leave()
                self._fight.log("[fs] pushed cleared gs2c_tower_progress directly")
            else:
                self._fight.log("[fs] WARNING: no live gate session -- cleared "
                         "gs2c_tower_progress DROPPED (stale tower_id/episode_id "
                         "may linger in the client until its next real push)")
            if self._fight.run_audit._audit_scope() is not None:
                state_store.clear_active_run(self._fight.account_id)
                self._fight.log("[fs] long_chapter_exit -- dropped resume pointer, "
                         "kept permanent chapter projections + audit log")
            else:
                state_store.clear_cleared_rooms(self._fight.account_id)
                self._fight.log("[fs] cleared persisted cleared-room record "
                         "(non-chapter exit)")
        return
