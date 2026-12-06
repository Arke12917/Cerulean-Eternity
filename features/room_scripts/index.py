# The tables the fight server looks up, gathered from every room script at start-up.
# A script is named by its file (such as "Sc0102.10120101"), and ROOM_EVENTS gains an entry for rooms only the scripts know.

import os

import gamedata
from features.fight_rooms import data as fight_rooms
from features.room_scripts import tables
from features.room_scripts.kinds import Event

SCENES_DIR = os.path.join(gamedata.DATA_DIR, "room_events", "raw")    # each room's script, as the game has it
GUIDE_SCREENS_FILE = os.path.join(gamedata.DATA_DIR, "guide_fight_ui.json")    # the fight screen's guides

# Rooms whose script is built by the game's code rather than the script files, so their NPC chains can only be rolled back whole.
# Found before the scripts add their own rooms.
BEHAVIOR_ROOMS = {room for room, info in fight_rooms.ROOM_EVENTS.items()
                  if isinstance(info, dict) and "behavior_loader" in str(info.get("source", ""))}

# Each scene's events, and what each script says (see features/room_scripts/tables for every table).
SCENE_EVENTS: dict = {}           # scene -> its events
NPC_EVENTS: dict = {}             # scene -> NPC -> what using it can do
REPEATABLE_NPCS: dict = {}        # scene -> NPCs that come back when used
FIRST_ENTRY_NPCS: dict = {}       # scene -> NPCs spawned on first entry
FINISH_VARIABLES: dict = {}       # scene -> variables marking something done, which saved runs keep
EXIT_VARIABLES: dict = {}         # scene -> done markers that open the exits
ONCE_MONSTER_AREAS: dict = {}     # scene -> areas that start a wave once
FINISH_STORIES: dict = {}         # room -> the story that finishes it
ENTRY_OBJECTS: dict = {}          # chapter 2 scene -> objects the server hides again after entry
ENTRY_AIR_WALLS: dict = {}        # scene -> invisible wall groups raised on every entry
REVERSIBLE_TIMELINES: dict = {}   # scene -> its reversible timelines
POST_WAVE_MODULES: dict = {}      # scene -> named events a wave calls that open an exit
FIGHT_END_DOORS: dict = {}        # scene -> exits that open when the fight ends
CALMING_HITS: dict = {}           # scene -> unit -> the hit that stops it attacking
CONTINUE_RECOVERY: dict = {}      # chapter 2 scene -> shared variables a resume past a guide must set
ESCORT_UNITS: set = set()        # unit kinds that are scaled-down escorts
SETTLE_AREAS: dict = {}           # scene -> areas that play the stage's closing story
NPC_CHAIN_ENDS: dict = {}         # scene -> NPC -> the named event that ends its chain
NPC_AFTER_EVENTS: dict = {}       # scene -> NPC -> the named event run after its chest
NPC_CHESTS: dict = {}             # scene -> NPC -> the chest its right answer gives
# Chapter 2's scenes, the only ones ENTRY_OBJECTS and CONTINUE_RECOVERY apply to.
CHAPTER2_SCRIPTS = {info.get("scene_logic_id") for info in fight_rooms.CHAPTER2_SCENES.values()
                    if isinstance(info, dict) and info.get("scene_logic_id")}


# Puts a scene's entry into a table, unless the scene has none.
def _keep(table: dict, key: str, value) -> None:
    if value:
        table[key] = value


# Rooms the room tables lack are added from their script, so everything can find their script by room.
def _add_room(script: dict, scene: str) -> None:
    try:
        room = script.get("room_id")
        if room and int(room) not in fight_rooms.ROOM_EVENTS:
            fight_rooms.ROOM_EVENTS[int(room)] = {"room_id": int(room), "scene_logic_id": scene,
                                                  "source": script.get("source") or "raw-only"}
    except (TypeError, ValueError):
        pass


# Adds the story that finishes the script's room, from the first script of that room that has one.
def _add_finish_story(script: dict, events: list) -> None:
    try:
        room = int(script.get("room_id"))
    except (TypeError, ValueError):
        return
    if room not in FINISH_STORIES:
        story = tables.finish_story(events)
        if story:
            FINISH_STORIES[room] = story


# Everything one script adds to the tables.
def _add_script(scene: str, script: dict) -> None:
    events = script.get("Events") or script.get("events") or []
    SCENE_EVENTS[scene] = events
    _keep(NPC_EVENTS, scene, tables.npc_events(events))
    _keep(REPEATABLE_NPCS, scene, tables.repeatable_npcs(events))
    _keep(FIRST_ENTRY_NPCS, scene, tables.first_entry_npcs(events))
    _keep(FINISH_VARIABLES, scene, tables.finish_variables(events))
    _keep(EXIT_VARIABLES, scene, tables.exit_variables(events))
    _keep(ONCE_MONSTER_AREAS, scene, tables.once_monster_areas(events))
    _add_room(script, scene)
    _add_finish_story(script, events)
    if scene in CHAPTER2_SCRIPTS:
        _keep(ENTRY_OBJECTS, scene, tables.entry_objects(events))
    _keep(ENTRY_AIR_WALLS, scene, tables.entry_air_walls(events))
    _keep(REVERSIBLE_TIMELINES, scene, tables.reversible_timelines(events))
    _keep(POST_WAVE_MODULES, scene, tables.post_wave_modules(events))
    _keep(FIGHT_END_DOORS, scene, tables.fight_end_doors(events))
    _keep(CALMING_HITS, scene, tables.calming_hits(events))
    if scene in CHAPTER2_SCRIPTS:
        _keep(CONTINUE_RECOVERY, scene, tables.continue_recovery(events))
    ESCORT_UNITS.update(tables.escort_units(events))
    _keep(SETTLE_AREAS, scene, tables.settle_areas(script, events))
    ends, afters, chests = tables.npc_chains(events, fight_rooms.CHEST_AWARDS)
    _keep(NPC_AFTER_EVENTS, scene, afters)
    _keep(NPC_CHAIN_ENDS, scene, ends)
    _keep(NPC_CHESTS, scene, chests)


# The script files, as (scene name, script), skipping any that cannot be read.
def _scripts():
    for name in os.listdir(SCENES_DIR):
        if not name.endswith(".json"):
            continue
        try:
            script = gamedata.read_json(os.path.join(SCENES_DIR, name))
        except Exception:
            continue
        yield name[:-5], script


# Fills the per-script tables. A script that breaks the reading stops it, keeping what was read before.
def _read_scripts() -> None:
    try:
        for scene, script in _scripts():
            _add_script(scene, script)
    except Exception as error:
        print(f"[fs] WARNING: could not read the room scripts in {SCENES_DIR}: {error}; "
              f"NPCs, doors and resuming will not work in some rooms", flush=True)


_read_scripts()


# Room -> the latest fight screen guide its script starts, after which the game shows the task banner.
# Rooms are numbered from the end of their script's name.
def _gating_guides() -> dict:
    try:
        guides = {int(key): value for key, value in gamedata.read_json(GUIDE_SCREENS_FILE).get("guides", {}).items()}
    except Exception as error:
        print(f"[fs] WARNING: could not load {GUIDE_SCREENS_FILE}: {error}; the task banner will not wait for guides",
              flush=True)
        guides = {}
    gating = {}
    try:
        for scene, events in SCENE_EVENTS.items():
            try:
                room = int(scene.rsplit(".", 1)[-1])
            except (ValueError, IndexError):
                continue
            latest = tables.gating_guides(events, guides)
            if latest:
                gating[room] = latest
    except Exception as error:
        print(f"[fs] WARNING: could not work out the guides rooms wait for: {error}", flush=True)
    return gating


GATING_GUIDES = _gating_guides()    # room -> the guides its task banner waits for


# The rooms whose own script continues the chapter stage, so the server need not.
def _continue_rooms() -> set:
    rooms = set()
    try:
        for room, info in fight_rooms.ROOM_EVENTS.items():
            events = SCENE_EVENTS.get((info or {}).get("scene_logic_id") or "")
            if events and any(event.get("Type") == Event.ON_CHAPTER_NODE_CONTINUE for event in events):
                rooms.add(room)
    except Exception as error:
        print(f"[fs] WARNING: could not list the stage-continuing rooms: {error}", flush=True)
    return rooms


CONTINUE_ROOMS = _continue_rooms()    # rooms that continue the stage themselves


# Chapter 2 room -> its areas that only trigger once, which a resumed run must not set off again.
def _once_areas() -> dict:
    areas = {}
    try:
        for room, info in fight_rooms.CHAPTER2_SCENES.items():
            scene = info.get("scene_logic_id")
            path = os.path.join(SCENES_DIR, f"{scene}.json")
            if not (scene and os.path.exists(path)):
                continue
            keys = tables.once_areas(gamedata.read_json(path))
            if keys:
                areas[int(room)] = keys
    except Exception as error:
        print(f"[fs] WARNING: could not list chapter 2's one-time areas: {error}; "
              f"resumed runs may replay earlier stages' waves", flush=True)
    return areas


ONCE_AREAS = _once_areas()    # chapter 2 room -> its one-time areas
