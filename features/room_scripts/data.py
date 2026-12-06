# Settings for the room scripts that the scripts themselves do not carry.
# Rooms are (floor, room number), floors by map number, and scenes by their script file's name.
# The hand-made ones are on the hardcoded tables list.

import os

import gamedata
from features.room_scripts.kinds import Event

# Behaviour rooms whose second library dialogue counts as done once chapter 1's stage 1-8 was finished.
# Their task banner is also sent at once.
DIALOG_ROOMS = {(1012, 15), (1012, 14)}
# (floor, room number, NPC) -> the named place to spawn it, instead of the script's.
# Tome of Fate floors 2 and 3 lack a start room, and the script's place is under the floor there.
NPC_POSITION_OVERRIDES = {(200110002, 0, 50007): "T3"}
# The words a chapter 2 riddle NPC's wrong answers contain.
WRONG_ANSWER_MARKERS = ("not the correct answer",)


# Chapter 2's riddle NPCs with one right option: NPC -> that option, counting from 1. NPCs with no wrong answers take any option.
def _riddle_answers() -> dict:
    path = os.path.join(gamedata.DATA_DIR, "ch2_choose_npc.json")
    try:
        answers = {}
        for npc, entry in gamedata.read_json(path).items():
            if npc.startswith("_") or not isinstance(entry, dict):
                continue
            replies = entry.get("event_result") or []
            wrong = [number for number, reply in enumerate(replies, start=1)
                     if reply and any(marker in reply for marker in WRONG_ANSWER_MARKERS)]
            right = [number for number, reply in enumerate(replies, start=1)
                     if reply and not any(marker in reply for marker in WRONG_ANSWER_MARKERS)]
            if wrong and len(right) == 1:
                answers[int(npc)] = right[0]
        return answers
    except Exception as error:
        print(f"[fs] WARNING: could not load {path}: {error}; riddle NPCs will accept any answer", flush=True)
        return {}


RIDDLE_ANSWERS = _riddle_answers()    # riddle NPC -> its right option


# Unit id -> its kind in the game's unit table, which some achievements ask about.
def _npc_kinds() -> dict:
    path = os.path.join(gamedata.DATA_DIR, "npc_kinds.json")
    try:
        return {int(key): int(kind) for key, kind in gamedata.read_json(path)["kinds"].items()}
    except Exception as error:
        print(f"[fs] WARNING: could not load {path}: {error}; kills will not count by unit kind", flush=True)
        return {}


NPC_KINDS = _npc_kinds()    # unit id -> kind
# The server numbers units it spawns from here.
# The game's own numbers start over on each launch and stay far below, so the two never meet.
SCENE_NPC_NUMBERS_FROM = 9_000_000
ESCORT_FALLBACK_LEVEL = 15    # a level for escorts that nothing reads (on the list of unused things)
# How long after a fresh entry the "next stage" shared variables are still sent again.
CONTINUE_RECOVERY_SECONDS = 25.0
# Scene -> where a continued run puts the hero, where the skipped stage story would have moved them.
CONTINUE_START_POSITIONS = {"Sc03.1003101": (20.51, 14.0, 47.89)}
# Opens every exit, for measuring positions on a device. Never on in normal play.
FORCE_ALL_EXITS_OPEN = False
# Room -> where to put the hero when a resume sends them back beside the exit leading on. Measured on a device.
EXIT_START_POSITIONS = gamedata.table("room_exit_tp_born_pos")
# How long after the first room load a continued run snaps the timelines played after the waves.
RESUME_CHAIN_SECONDS = 13.0
# Names the game gives its invisible walls and stone gates.
# Objects shown on entry with these block the way, so a cleared room hides them again.
WALL_NAMES = ("FX_KQQ", "空气墙", "石门")
# Event type -> (the script field that tells its branches apart, the name the run history saves it under).
EVENT_MATCH_FIELDS = {
    Event.FINISH_INTERACT_NPC: ("NPCId", "npc_id"),
    Event.STORY_BEGIN: ("StoryId", "story_id"),
    Event.STORY_END: ("StoryId", "story_id"),
    Event.PLAY_TIMELINE_END: ("TimelineName", "timeline"),
    Event.ENTER_AREA: ("Key", "key"),
    Event.ON_HIT_NPC: ("NPCName", "npc_name"),
}
