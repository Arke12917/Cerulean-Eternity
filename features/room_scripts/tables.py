# What each room script says, one function per table the fight server reads.
# Each takes a script's events (or the whole script) and returns that table's entry for the scene, empty if the scene has none.

from typing import Optional
import re

from features.room_scripts.kinds import Action, Event
from features.room_scripts.walk import actions, parts, timeline_key

# A unit spawned at this level or above is a story escort the game levels up out of reach, to be scaled down.
ESCORT_LEVEL = 900
# The effect that marks a chest's riddle chain in scripts, numbered by the chain's variable.
CHEST_GUIDE_EFFECT = re.compile(r"Fx_Common_BoxGuide(\d+)")
STORY_BEGIN_CONDITION = 7    # the finish condition that starts a stage's closing story


# The events of one type.
def _of_type(events: list, kind: int) -> list:
    return [event for event in events if event.get("Type") == kind]


# Whether any action under `node` is of one type.
def _does(node, kind: int) -> bool:
    return any(action.get("Type") == kind for action in actions(node))


# NPC -> what using it can do, from the scene's "used an NPC" events.
# Each entry has the event's condition: "cv", whether it is reversed ("inc") and saved ("forever").
# "fmv" is the variable that finishing it sets.
def npc_events(events: list) -> dict:
    by_npc: dict = {}
    for event in _of_type(events, Event.FINISH_INTERACT_NPC):
        condition = {"cv": event.get("ConditionVariable") or "", "inc": bool(event.get("IsNotCondition")),
                     "forever": bool(event.get("IsForeverVariable"))}
        for branch in event.get("ConditionActions") or []:
            npc = branch.get("NPCId")
            if npc:
                by_npc.setdefault(int(npc), []).append(dict(condition, fmv=branch.get("FinishMarkVariable") or ""))
    return by_npc


# The NPCs that spawn themselves again when used, so they never count as used up.
def repeatable_npcs(events: list) -> set:
    found = set()
    for event in _of_type(events, Event.FINISH_INTERACT_NPC):
        for branch in event.get("ConditionActions") or []:
            npc = branch.get("NPCId")
            if npc and any(action.get("Type") == Action.ADD_FUNCTION_NPC and action.get("NPCId") == npc
                           for action in branch.get("Actions") or []):
                found.add(int(npc))
    return found


# The NPCs spawned on first entry: {"npc_id", "pos_key" (the named place), "rotation", "name"}.
def first_entry_npcs(events: list) -> list:
    return [{"npc_id": int(action["NPCId"]), "pos_key": action["PosKey"], "rotation": action.get("Rotation", 0),
             "name": action.get("Name") or ""}
            for event in _of_type(events, Event.ON_FIRST_ENTER) for action in event.get("Actions") or []
            if action.get("Type") == Action.ADD_FUNCTION_NPC and action.get("NPCId") and action.get("PosKey")]


# The variables that mark something in the scene as done, which a saved run keeps.
def finish_variables(events: list) -> set:
    found = set()
    for event in events:
        if event.get("FinishMarkVariable"):
            found.add(event.get("FinishMarkVariable"))
        for branch in event.get("ConditionActions") or []:
            if branch.get("FinishMarkVariable"):
                found.add(branch.get("FinishMarkVariable"))
    return found


# The done markers of events that open the exits.
def exit_variables(events: list) -> set:
    return {event.get("FinishMarkVariable") for event in events
            if event.get("FinishMarkVariable")
            and any(action.get("Type") == Action.CREATE_ALL_TRANSMIT for action in event.get("Actions") or [])}


# The areas that start a monster wave once and are then removed for good.
def once_monster_areas(events: list) -> set:
    return {branch.get("Key") for event in _of_type(events, Event.ENTER_AREA)
            for branch in event.get("ConditionActions") or []
            if branch.get("Key") and branch.get("IsRemoveAfterEnter") and branch.get("IsRemoveForever")
            and any(action.get("Type") == Action.ADD_MONSTER for action in branch.get("Actions") or [])}


# The first story whose start or end finishes the room, or None.
def finish_story(events: list) -> Optional[int]:
    for event in events:
        if event.get("Type") not in (Event.STORY_END, Event.STORY_BEGIN):
            continue
        for branch in event.get("ConditionActions") or []:
            story = branch.get("StoryId")
            if story and any(action.get("Type") == Action.FINISH_END for action in branch.get("Actions") or []):
                return int(story)
    return None


# Whether an event runs on every entry, whatever the variables.
def _every_entry(event: dict) -> bool:
    return event.get("Type") == Event.ON_ENTER and not (event.get("ConditionVariable") or "")


# The scene objects shown on every entry and never hidden by the script, which the server must hide instead.
def entry_objects(events: list) -> set:
    shown, hidden = set(), set()
    for event in events:
        every_entry = _every_entry(event)
        for part in parts(event):
            if part.get("Type") == Action.SET_SCENE_OBJ_VISIBLE and isinstance(part.get("ObjName"), str):
                if not part.get("Visible"):
                    hidden.add(part["ObjName"])
                elif every_entry:
                    shown.add(part["ObjName"])
    return shown - hidden


# The groups of invisible walls raised on every entry and never dropped again by those events.
def entry_air_walls(events: list) -> set:
    raised, dropped = set(), set()
    for event in events:
        if not _every_entry(event):
            continue
        for part in parts(event):
            group = part.get("GroupID")
            if group is None:
                continue
            if part.get("Type") == Action.OPEN_FIGHT_AIR_WAVE_GROUP:
                raised.add(int(group))
            elif part.get("Type") == Action.CLOSE_FIGHT_AIR_WAVE_GROUP:
                dropped.add(int(group))
    return raised - dropped


# The scene's reversible timelines: comparable path -> the script's path, platform, rewind and whether saved.
def reversible_timelines(events: list) -> dict:
    found = {}
    for part in parts(*events):
        if part.get("Type") == Action.PLAY_REVERSIBLE_TIMELINE and isinstance(part.get("Path"), str) and part["Path"]:
            found[timeline_key(part["Path"])] = {"path": part["Path"], "plat": part.get("Plat") or "",
                                                 "rewind": part.get("Rewind") or 0,
                                                 "save": bool(part.get("IsSaveState"))}
    return found


# The named events a monster wave calls once it dies.
def _wave_events(events: list) -> set:
    found: set = set()
    for part in parts(*events):
        if part.get("Type") == Action.ADD_MONSTER:
            found.update(nested.get("CustomEventName") for nested in parts(part.get("RefreshCfg") or {})
                         if nested.get("CustomEventName"))
    return found


# The named events a wave calls that open an exit, in the script's order.
def post_wave_modules(events: list) -> list:
    called = _wave_events(events)
    return [event.get("EventName") for event in _of_type(events, Event.FUNC_MODULE)
            if event.get("EventName") and event.get("EventName") in called
            and any(part.get("Type") == Action.OPEN_APPOINT_TP_DIR for part in parts(event))]


# The exit directions that only open when the room's fight ends.
def fight_end_doors(events: list) -> set:
    return {int(action["Direction"]) for event in _of_type(events, Event.FIGHT_END) for action in actions(event)
            if action.get("Type") == Action.OPEN_APPOINT_TP_DIR and action.get("Direction") is not None}


# Unit name -> (event number, branch number) of the hit that makes it stop attacking.
def calming_hits(events: list) -> dict:
    found = {}
    for number, event in enumerate(events):
        if event.get("Type") != Event.ON_HIT_NPC:
            continue
        for branch_number, branch in enumerate(event.get("ConditionActions") or []):
            name = branch.get("NPCName")
            if name and any(action.get("Type") == Action.SET_CD_NPC_INOFFENSIVE and action.get("NpcName") == name
                            for action in actions(branch)):
                found[name] = (number, branch_number)
    return found


# The shared variables set anywhere in the events of one type, to their last values read.
def _shared_variables(events: list, kind: int) -> dict:
    values = {}
    for event in _of_type(events, kind):
        for part in parts(event):
            if part.get("Type") == Action.SET_SYNC_VAR and isinstance(part.get("Key"), str) and part.get("Key"):
                values[part["Key"]] = part.get("Value")
    return values


# Shared variables the "next stage" event sets one way and a picture guide event sets back: name -> the value the guide sets.
# A resume that skips the guide must set them.
def continue_recovery(events: list) -> dict:
    after_continue = _shared_variables(events, Event.ON_CHAPTER_NODE_CONTINUE)
    after_guide = _shared_variables(events, Event.TEXTURE_GUIDE_FINISH)
    return {name: after_guide[name] for name in after_continue
            if name in after_guide and after_guide[name] != after_continue[name]}


# The unit kinds the scene spawns at an escort level.
def escort_units(events: list) -> list:
    return [int(part["ResId"]) for part in parts(*events)
            if part.get("Type") == Action.ADD_NPC_BY_POS_KEY and part.get("ResId")
            and isinstance(part.get("Level"), (int, float)) and part["Level"] >= ESCORT_LEVEL]


# The story the room's finish conditions start once it is done, or None.
# The scripts keep the conditions as a table or a list ("FinishiConditionDict" is the game's spelling).
def _closing_story(script: dict) -> Optional[int]:
    conditions = script.get("FinishiConditionDict") or script.get("finish_condition_types")
    if isinstance(conditions, dict):
        entry = conditions.get(str(STORY_BEGIN_CONDITION)) or conditions.get(STORY_BEGIN_CONDITION)
        return entry.get("StoryId") if isinstance(entry, dict) else None
    if (isinstance(conditions, list) and len(conditions) >= STORY_BEGIN_CONDITION
            and isinstance(conditions[STORY_BEGIN_CONDITION - 1], dict)):
        return conditions[STORY_BEGIN_CONDITION - 1].get("StoryId")
    return None


# The areas whose entry plays the room's closing story, which settles its stage.
def settle_areas(script: dict, events: list) -> set:
    story = _closing_story(script)
    if not story:
        return set()
    return {branch.get("Key") for event in _of_type(events, Event.ENTER_AREA)
            for branch in event.get("ConditionActions") or []
            if branch.get("Key") and any(part.get("Type") == Action.PLAY_STORY and part.get("StoryId") == story
                                         for part in parts(branch))}


# For NPCs spawned only once a variable is set: NPC -> that variable, and NPC -> the named place.
# Area events spawn them, or a named event whose only action it is; a later one wins.
def _gated_spawns(events: list) -> tuple:
    variables, places = {}, {}

    # Notes one spawn that waits for `variable`.
    def note(action: dict, variable: str) -> None:
        variables[int(action["NPCId"])] = variable
        if action.get("PosKey"):
            places[int(action["NPCId"])] = action["PosKey"]

    for event in _of_type(events, Event.ENTER_AREA):
        variable = event.get("ConditionVariable") or ""
        if not variable:
            continue
        for branch in event.get("ConditionActions") or []:
            for action in branch.get("Actions") or []:
                if action.get("Type") == Action.ADD_FUNCTION_NPC and action.get("NPCId"):
                    note(action, variable)
    for event in _of_type(events, Event.FUNC_MODULE):
        variable = event.get("ConditionVariable") or ""
        spawn = event.get("Actions") or []
        if len(spawn) == 1 and spawn[0].get("Type") == Action.ADD_FUNCTION_NPC and spawn[0].get("NPCId") and variable:
            note(spawn[0], variable)
    return variables, places


# What a scene's named events say about its NPC chains. Gives their names and variable -> event setting it.
# Also variable -> the NPC of an event spawning it with other things, and chest variables marked by the effect.
def _chain_modules(events: list) -> tuple:
    names, setters, props, chest_variables = set(), {}, {}, set()
    for event in _of_type(events, Event.FUNC_MODULE):
        name = event.get("EventName")
        if name:
            names.add(name)
        variable = event.get("ConditionVariable") or ""
        steps = event.get("Actions") or []
        if len(steps) > 1 and variable:
            for action in steps:
                if action.get("Type") == Action.ADD_FUNCTION_NPC and action.get("NPCId"):
                    props[str(variable)] = int(action["NPCId"])
        for action in steps:
            if action.get("Type") == Action.SET_FOREVER_VARIABLE and action.get("Variable") and name:
                setters[str(action["Variable"])] = name
            if action.get("Type") == Action.SET_SCENE_OBJ_VISIBLE and isinstance(action.get("ObjName"), str):
                found = CHEST_GUIDE_EFFECT.search(action["ObjName"])
                if found:
                    chest_variables.add(found.group(1))
    return names, setters, props, chest_variables


# The scene's chains of riddle NPCs, as three NPC tables. First, the named event that ends the NPC's chain.
# Second, the one run after its chest ("BOXAFTER" and its variable).
# Third, the chest the last NPC's right answer gives. The script does not spawn it, so the server does.
# `chests` lists the chests with awards.
def npc_chains(events: list, chests: dict) -> tuple:
    gated, places = _gated_spawns(events)
    names, setters, props, chest_variables = _chain_modules(events)
    spawned = {int(part["TreasureChestId"]) for part in parts(*events)
               if part.get("Type") == Action.ADD_TREASURE_CHEST and part.get("TreasureChestId") is not None}
    ends, afters, rewards = {}, {}, {}
    for npc, variable in gated.items():
        if setters.get(str(variable)):
            ends[npc] = setters[str(variable)]
        after = "BOXAFTER" + str(variable)
        if after in names:
            afters[npc] = after
        try:
            chest = int(variable)
        except (TypeError, ValueError):
            continue
        if str(variable) in chest_variables and chest in chests and chest not in spawned:
            rewards[npc] = {"chest_id": chest, "pos_key": places.get(npc), "prop_npc_id": props.get(str(variable))}
    return ends, afters, rewards


# The areas that only trigger once: removed after use, by a setting or by their own action.
def once_areas(script: dict) -> list:
    keys = []
    for event in script.get("Events") or []:
        if event.get("Type") != Event.ENTER_AREA:
            continue
        for branch in event.get("ConditionActions") or []:
            key = branch.get("Key")
            if not key:
                continue
            removes_itself = any(action.get("Type") == Action.REMOVE_AREA and action.get("AreaName") == key
                                 for action in branch.get("Actions") or [])
            if branch.get("IsRemoveForever") or branch.get("IsRemoveAfterEnter") or removes_itself:
                keys.append(key)
    return sorted(set(keys))


# The latest fight screen guide a room starts (highest "sort" in `guides`), as a sorted tuple of ids.
# Empty without one. The game shows the task banner only after it.
def gating_guides(events: list, guides: dict) -> tuple:
    started = {int(action["GuideId"]) for event in events for action in actions(event)
               if action.get("Type") == Action.START_GUIDE and action.get("GuideId")}
    ranked = [(guide, guides[guide]["sort"]) for guide in started if guide in guides]
    if not ranked:
        return ()
    latest = max(order for _guide, order in ranked)
    return tuple(sorted(guide for guide, order in ranked if order == latest))
