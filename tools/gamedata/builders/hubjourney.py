# Builds the hub scene journey event file (the cutscenes the hub plays between story chapters) from the client's scene_journey tables.
# The file is listed in FILES below with the functions that read its parts (see filesbuild.py).
from typing import Any, Callable, Dict, Optional

import configtree
import filesbuild
import recipes
from filesbuild import listed

# The condition types an event can wait for, with the kind and the name of the id in the file: a chapter node finished, an episode passed, another journey event finished.
GATE_KINDS = {1083: ("node_finished", "node_id"), 1024: ("episode_passed", "episode_id"), 1170: ("journey_event_finished", "event_id")}


# The gate of a condition id as {"type": kind, <id name>: the first parameter}; None when the event has no condition.
def gate(condition_id: Optional[int]) -> Any:
    if not condition_id:
        return None
    condition = configtree.load_table("XLS/condition/condition.lua")[condition_id]
    kind, name = GATE_KINDS[condition["Type"]]
    return {"type": kind, name: listed(condition["Param"])[0]}


# {event id: how the event is shown and what starts and ends it}: the order, the settle button state, whether it is forced, its weight, the event that must be complete first, the start gate,
# the gate that completes it by itself, and the flag the client sets for events it ignores.
def events() -> Any:
    out = {}
    for key, row in sorted(configtree.load_table("XLS/scene_journey/scene_journey_event.lua").items()):
        event: Dict[str, Any] = {"sort": row["Sort"], "settle_btn_state": row["SettleBtnState"], "compulsory": row["Compulsory"], "weight": row["Weight"]}
        if row.get("PreEventId"):
            event["pre_event_id"] = row["PreEventId"]
        if row.get("IgnoreEvent"):
            event["ignore_event"] = row["IgnoreEvent"]
        event["gate"] = gate(row.get("Condition"))
        if row.get("FinishCondition"):
            event["finish_gate"] = gate(row["FinishCondition"])
        out[str(key)] = event
    return out


# {event id: {step: [the actions of the step]}}: what the client plays, as its own step table lists it (a reference; the server does not act on it).
# A parameter the client's table leaves out stays in its place as null, so the ones after it keep their position (the actions read their parameters by position).
def steps() -> Any:
    out: Dict[str, Dict[str, Any]] = {}
    for _, row in sorted(configtree.load_table("XLS/scene_journey/scene_journey_event_step.lua").items()):
        action: Dict[str, Any] = {}
        if row.get("ActionIdList"):
            action["action_id_list"] = listed(row["ActionIdList"])
        if row.get("ActionId"):
            action["action_id"] = row["ActionId"]
        if row.get("InteractionActionId"):
            action["interaction_action_id"] = row["InteractionActionId"]
        if row.get("DelayTime"):
            action["delay_time"] = row["DelayTime"]
        if row.get("Params"):
            action["params"] = recipes.as_dumped(row["Params"], pad=True)
        out.setdefault(str(row["EventId"]), {}).setdefault(str(row["Step"]), []).append(action)
    return out


# The files and their parts: {file below gate/: {top-level key: reader}}; the quoted file names at the start of the lines are what build.py lists as this module's outputs.
FILES: Dict[str, Dict[str, Callable[[], Any]]] = {
    "data/scene_journey_events.json": {"events": events, "steps": steps},
}


# Builds every file of FILES; returns how many were written.
def build() -> int:
    return filesbuild.write_files(FILES)


if __name__ == "__main__":
    print(build(), "journey files")
