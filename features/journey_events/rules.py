# Which hub events are closed, open or done. The game plays each cutscene itself; the server only says which state it is in.

import os
from typing import Callable

import gamedata
import state_store
from features.trial_of_prophecy import trial

# The event states, in the game's SCENE_JOURNEY_EVENT_STATE numbers.
NOT_OPEN, UNDER_WAY, COMPLETE = 0, 1, 2


# {event id: event} from the game's data, or empty (with a warning) if unreadable.
# An event has a "gate" that opens it and may have a "finish_gate", a "pre_event_id" and a "related_node_id".
def _load() -> dict:
    path = os.path.join(gamedata.DATA_DIR, "scene_journey_events.json")
    try:
        events = {int(key): event for key, event in (gamedata.read_json(path).get("events") or {}).items()}
        print(f"[gate] STARTUP: loaded {len(events)} scene journey event(s) from scene_journey_events.json")
        return events
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; scene journey events will not be pushed")
        return {}


# Every hub event by its id.
EVENTS = _load()


# Whether the account has finished this story stage.
def _node_finished(account_id: str, gate: dict) -> bool:
    return int(gate["node_id"]) in set(state_store.get_finished_node_ids(account_id))


# Whether the account has finished this other hub event.
def _event_finished(account_id: str, gate: dict) -> bool:
    return int(gate["event_id"]) in set(state_store.get_finished_journey_event_ids(account_id))


# Whether the account has passed this stage. Three places record a pass: EX best times, passed stages and Trial of Prophecy.
def _episode_passed(account_id: str, gate: dict) -> bool:
    episode_id = int(gate["episode_id"])
    return (state_store.get_ex_point_best_time(account_id, episode_id) is not None
            or episode_id in set(state_store.get_episodes_passed(account_id))
            or bool(trial.rec(trial.load(account_id), episode_id)["passed"]))


# How each gate type in the event data is checked.
GATE_CHECKS = {"node_finished": _node_finished, "journey_event_finished": _event_finished, "episode_passed": _episode_passed}


# Whether a gate is met. No gate, a broken gate or an unknown type counts as not met; the last two are logged to `log`.
def gate_met(account_id: str, gate: dict, log: Callable[[str], None]) -> bool:
    if not gate or not account_id:
        return False
    kind = gate.get("type")
    check = GATE_CHECKS.get(kind)
    if check is None:
        log(f"[gate] WARNING: unknown journey gate type {kind!r} -- treating as NOT_OPEN")
        return False
    try:
        return check(account_id, gate)
    except Exception as error:
        log(f"[gate] journey gate eval failed ({gate}): {error}")
        return False


# One event's state, not yet counting its pre-event.
# An open event whose finish gate is already met is saved as done and added to `finished`.
def _own_state(account_id: str, event_id: int, finished: set, log: Callable[[str], None]) -> int:
    event = EVENTS[event_id]
    if event.get("ship_disabled"):    # an event the data switches off because the server cannot support it
        return NOT_OPEN
    if event_id in finished:
        return COMPLETE
    if not gate_met(account_id, event.get("gate"), log):
        return NOT_OPEN
    if gate_met(account_id, event.get("finish_gate"), log):
        state_store.mark_journey_event_finished(account_id, event_id)
        finished.add(event_id)
        log(f"[gate] journey event {event_id} finish_gate already met -- auto-marked COMPLETE")
        return COMPLETE
    return UNDER_WAY


# Every event's state, by id. Working them out also saves the events that turn out to be done.
def states(account_id: str, log: Callable[[str], None]) -> dict:
    if not account_id or not EVENTS:
        return {}
    finished = set(state_store.get_finished_journey_event_ids(account_id))
    result = {event_id: _own_state(account_id, event_id, finished, log) for event_id in sorted(EVENTS)}
    # An open event stays closed until its pre-event is done. This runs last because a pre-event may have the higher id.
    for event_id, event in EVENTS.items():
        pre_event = event.get("pre_event_id")
        if result.get(event_id) == UNDER_WAY and pre_event is not None and result.get(int(pre_event)) != COMPLETE:
            result[event_id] = NOT_OPEN
    return result
