# The hero switch of a fight: the player takes over another hero of the squad.

from features.coop import ghosts as coop_ghosts


# The hero switch behaviour of the client messages.
class SwitchHero:
    # Answers the player switching the controlled hero: notes the new hero, relays it to the co-op lobby, and acknowledges.
    # A check without a hero is only acknowledged.
    def _on_check_switch_hero(self, request) -> None:
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        _sw_uuid = body.get("uuid") if body else None
        if proto_name == "c2gs_switch_hero" and _sw_uuid is not None:
            self._fight._active_hero_uuid = int(_sw_uuid)
            self._fight.log(f"[fs] c2gs_switch_hero -> active hero uuid now "
                     f"{self._fight._active_hero_uuid} "
                     f"(buddy {self._fight._hero_uuid_to_buddy_id.get(int(_sw_uuid))})")
            try:
                coop_ghosts.relay_switch(self._fight)
            except Exception as e:
                self._fight.log(f"[coop] relay_switch failed: {e}")
            if getattr(self._fight.tome, "_equation_magic_applied", None):
                self._fight.tome._sync_equation_magics()
        else:
            self._fight.log(f"[fs] {proto_name} uuid={_sw_uuid} -- ack errcode=0")
        if session_id is not None:
            self._fight.send_reply(proto_name, session_id, {"errcode": 0}, proto_id)
        return
