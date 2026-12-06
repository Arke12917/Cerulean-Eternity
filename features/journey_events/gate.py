# Scene journey events on the game server: sends the event states and records finished events.

from typing import Callable, NamedTuple

import state_store
from core import node_states
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.journey_events import rules


# What finishing an event needs from the story, which owns the chapter map.
class JourneyServices(NamedTuple):
    grant_node_rewards: Callable    # (stage, is its first clear): gives the stage's rewards
    push_node_unlock: Callable      # (changed stages): shows them on the chapter map
    next_main_node: Callable        # (stage): the main story stage after it, or None


# One player's hub events.
class JourneyEvents:
    # `player` is the connection; `services` is what an event's finish changes outside this feature.
    def __init__(self, player: Connection, services: JourneyServices) -> None:
        self._player = player        # the connection these belong to
        self._services = services    # the story map functions

    # Tells `router` which messages are these, so that the list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_scene_journey_event_finish", self._on_finish)

    # Sends every event's state, at login and whenever progress may have opened or finished one. An error is only logged.
    def push_list(self) -> None:
        if not rules.EVENTS:
            return
        try:
            states = rules.states(self._player.account_id, self._player.log)
            events = [{"id": event_id, "state": state} for event_id, state in sorted(states.items())]
            self._player.push("gs2c_scene_journey_event_list", {"scene_journey_events": events})
            self._player.log(f"[gate] pushed gs2c_scene_journey_event_list ({len(events)} events: {states})")
        except Exception as error:
            self._player.log(f"[gate] push scene_journey_event_list failed: {error}")

    # push_list() as the fight server calls it after a story stage is finished.
    def refresh(self) -> None:
        self.push_list()
        self._player.log("[gate] pushed gs2c_scene_journey_event_list refresh (direct in-process push)")

    # The game finished an event's cutscene. The answer is "success" first, whatever the id.
    # Only an event that is under way is finished: the game plays the cutscene only for those.
    # Nothing stopped a message naming a closed, unknown or finished event, which was saved as finished.
    # That also gave its story stage's rewards.
    def _on_finish(self, request: Request) -> None:
        event_id = request.body.get("scene_journey_event_id") if request.body else None
        self._player.reply(request, {"errcode": OK})
        self._player.log(f"[gate] {request.name} id={event_id}")
        if event_id is None or not self._player.account_id:
            return
        if rules.states(self._player.account_id, self._player.log).get(event_id) != rules.UNDER_WAY:
            self._player.log(f"[gate] {request.name} id={event_id} ignored: that event is not under way")
            return
        state_store.mark_journey_event_finished(self._player.account_id, event_id)
        self._push_state(int(event_id), rules.COMPLETE)
        node_id = (rules.EVENTS.get(int(event_id)) or {}).get("related_node_id")
        if node_id and node_id not in set(state_store.get_finished_node_ids(self._player.account_id)):
            self._finish_node(int(event_id), node_id)
        self.push_list()

    # Helpers

    # Some events stand in for a story stage: that stage is finished and the next one unlocked.
    def _finish_node(self, event_id: int, node_id: int) -> None:
        self._services.grant_node_rewards(node_id, state_store.mark_node_finished(self._player.account_id, node_id))
        changed = [{"node_id": node_id, "state": node_states.FINISHED}]
        next_node = self._services.next_main_node(node_id)
        if next_node:
            changed.append({"node_id": next_node, "state": node_states.UNLOCKED})
        self._services.push_node_unlock({"nodes": changed})
        self._player.log(f"[gate] journey event {event_id} completion -> marked related node {node_id} finished, "
                         f"pushed unlock ({changed})")

    # Sends one event's new state. An error is only logged.
    def _push_state(self, event_id: int, state: int) -> None:
        try:
            self._player.push("gs2c_scene_journey_event_update", {"scene_journey_event": {"id": event_id, "state": state}})
            self._player.log(f"[gate] pushed gs2c_scene_journey_event_update (id={event_id}, state={state})")
        except Exception as error:
            self._player.log(f"[gate] push scene_journey_event_update failed: {error}")
