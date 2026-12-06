# The small messages of the game that a fight answers: acknowledgements, relays to the co-op lobby and story records.

from typing import TYPE_CHECKING
import state_store

from features.battle_team.fight_switch_hero import SwitchHero
from features.coop import enemies as coop_enemies
from features.coop import ghosts as coop_ghosts
from features.coop import war as coop_war
from features.fight_connection.fight_leave import LeaveScene
from core.router import Request
from core.router import Router

if TYPE_CHECKING:
    from fighted import Session as FightSession


# The client messages of one fight connection.
class ClientMessages(SwitchHero, LeaveScene):
    # `fight` is the fight session whose client messages these are.
    def __init__(self, fight: "FightSession") -> None:
        self._fight = fight    # the fight session this belongs to

    # Tells `router` which messages this feature answers.
    def register(self, router: Router) -> None:
        router.add("c2gs_module_ready", self._on_module_ready)
        router.add("c2gs_check_switch_hero", self._on_check_switch_hero)
        router.add("c2gs_switch_hero", self._on_check_switch_hero)
        router.add("c2gs_slated_settlement", self._on_slated_settlement)
        router.add("c2gs_quit_scene", self._on_quit_scene)
        router.add("c2gs_chapter_quit", self._on_chapter_quit)
        router.add("c2gs_cast_skill", self._on_cast_skill)
        router.add("c2gs_stop_skill", self._on_cast_skill)
        router.add("c2gs_cast_missile", self._on_cast_skill)
        router.add("c2gs_missile_explosion", self._on_cast_skill)
        router.add("c2gs_remove_missile", self._on_cast_skill)
        router.add("c2gs_client_behavior_add_condtion_value", self._on_client_behavior_add_condtion_value)
        router.add("c2gs_add_story_record", self._on_add_story_record)

    # Answers the game's report that a module is ready.
    def _on_module_ready(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        if session_id is not None:
            self._fight.send_reply("c2gs_module_ready", session_id, {"errcode": 0}, proto_id)
        self._fight.log("[fs] answered c2gs_module_ready")
        return

    # Answers the game's report that the settlement is slated; the server settles on its own, so nothing else is done.
    def _on_slated_settlement(self, request: Request) -> None:
        proto_id = request.proto_id
        session_id = request.session_id
        if session_id is not None:
            self._fight.send_reply("c2gs_slated_settlement", session_id, {"errcode": 0}, proto_id)
        self._fight.log("[fs] answered c2gs_slated_settlement")
        return

    # Answers a skill or missile report: relays a cast or stop to the co-op lobby and traces the missiles, then acknowledges.
    def _on_cast_skill(self, request: Request) -> None:
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        if proto_name in ("c2gs_cast_skill", "c2gs_stop_skill"):
            try:
                coop_war.trace(self._fight, proto_name, body)
                if proto_name == "c2gs_cast_skill":
                    coop_ghosts.relay_cast(self._fight, body)
                else:
                    coop_ghosts.relay_stop(self._fight, body)
            except Exception as e:
                self._fight.log(f"[coop] relay_cast failed: {e}")
        if proto_name in ("c2gs_cast_missile", "c2gs_remove_missile"):
            try:
                coop_enemies.trace_missile(self._fight, proto_name, body)
            except Exception as e:
                self._fight.log(f"[coop] trace_missile failed: {e}")
        if session_id is not None:
            self._fight.send_reply(proto_name, session_id, {"errcode": 0}, proto_id)
        return

    # Answers the game's report that a story was played in a room: saves the record for the account and audits it.
    def _on_add_story_record(self, request: Request) -> None:
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        story_id = body.get("story_id")
        room_id = body.get("room_id")
        if session_id is not None:
            self._fight.send_reply(proto_name, session_id, {
                "errcode": 0,
                "story_id": story_id,
                "room_id": room_id,
                }, proto_id)
        if self._fight.account_id and room_id is not None and story_id is not None:
            state_store.mark_story_record(self._fight.account_id, room_id, story_id)
            self._fight.run_audit._audit("story_record", {"room_id": room_id, "story_id": story_id})
        self._fight.log(f"[fs] answered c2gs_add_story_record story_id={story_id} "
                 f"room_id={room_id}")
        return

    # Answers the game's report of progress on a stage goal: adds the value to the goal's count.
    def _on_client_behavior_add_condtion_value(self, request: Request) -> None:
        proto_name = request.name
        proto_id = request.proto_id
        session_id = request.session_id
        body = request.body
        cid = (body or {}).get("id")
        val = (body or {}).get("value", 1)
        if session_id is not None:
            self._fight.send_reply(proto_name, session_id, {"errcode": 0}, proto_id)
        if cid is not None:
            self._fight._linear_condition_progress[cid] = (
                self._fight._linear_condition_progress.get(cid, 0) + int(val or 1))
            self._fight.log(f"[fs] client_behavior_add_condtion_value id={cid} "
                     f"+{val} -> {self._fight._linear_condition_progress[cid]}")
        return
