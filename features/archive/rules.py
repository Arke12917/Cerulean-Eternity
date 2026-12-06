# Which Archive entries a player has unlocked and not yet looked at, and the entries as the game receives them.

import os
from typing import Optional

import gamedata
import state_store

# The kinds of Archive entry in the game's messages: the numbers of the game's ARCH_TYPE list.
CONCERN_NET = 1              # character news
WORLD_DICTIONARY = 2         # glossary
ENEMY_INFORMATION = 3        # enemy pages
STORY_VIDEOS = 5             # story recaps ("move video" in the game)
ALBUM = 6                    # photo album
WEAPONS = 7                  # weapon pages
PUZZLES = 9                  # ancient mark pages
# 4 (outfits) and 8 (relics) are in the game's list too; the server saves nothing for them.

# What saving a single "I looked at it" does for each kind.
MARK_READ = {
    CONCERN_NET: state_store.mark_concern_net_read,
    WORLD_DICTIONARY: state_store.mark_world_dic_read,
    ENEMY_INFORMATION: state_store.mark_enemy_intel_read,
    STORY_VIDEOS: state_store.mark_story_recap_read,
    ALBUM: state_store.mark_album_read,
    WEAPONS: state_store.mark_equip_archive_read,
    PUZZLES: state_store.mark_puzzle_read,
}
# The kinds the server also saves when the game marks many at once: not enemy pages or recaps (as the server always has).
MARKED_IN_BATCHES = {CONCERN_NET, WORLD_DICTIONARY, ALBUM, WEAPONS, PUZZLES}

# Enemy pages let players rate an enemy and choose a reaction; the server keeps neither, so every page sends these.
NO_ENEMY_SCORE = {"fraction": 0, "difficulty": 0}
# "No reaction chosen" on an enemy page.
NO_GESTURE = 0
# "Never rated" and "reaction never reset", as times.
NEVER = 0


# The result of `build` applied to the data file `file_name`, or `empty` with a warning if it cannot be read.
# So a missing or broken file leaves one Archive page empty instead of stopping the server.
def _load(file_name: str, catalog: str, build, empty):
    path = os.path.join(gamedata.DATA_DIR, file_name)
    try:
        return build(gamedata.read_json(path))
    except Exception as error:
        print(f"[gate] WARNING: could not load {path}: {error}; the {catalog} will be empty")
        return empty


# {entry id: the story stage that unlocks it, or None when it is open from the start}, from a list of entries.
def _node_gates(entries: list) -> dict:
    return {int(entry["id"]): (int(entry["node_id"]) if entry.get("node_id") is not None else None) for entry in entries}


# The glossary: (all ids, the stage that unlocks each, the ids the game never unlocks).
def _glossary(data: dict) -> tuple:
    entries = data["entries"]
    return ([int(entry["id"]) for entry in entries], _node_gates([entry for entry in entries if not entry.get("permalock")]),
            {int(entry["id"]) for entry in entries if entry.get("permalock")})


# The catalogs come from the game's Archive tables, one data file each.
# Glossary ids, their unlock stages, and the entries that stay locked forever.
WORLD_DICTIONARY_IDS, WORLD_DICTIONARY_NODE_GATE, WORLD_DICTIONARY_PERMALOCKED = _load(
    "world_dictionary_ids.json", "World Dictionary catalog", _glossary, ([], {}, set()))
# Photo ids of the album and the stage that unlocks each.
ALBUM_NODE_GATE = _load("album_ids.json", "Photo Album catalog", lambda data: _node_gates(data["entries"]), {})
# Story recap ids and the stage that unlocks each.
STORY_RECAP_NODE_GATE = _load("story_recap_ids.json", "Story Recap catalog", lambda data: _node_gates(data["entries"]), {})
# Every enemy that has an Archive page.
ENEMY_INTEL_IDS = _load("enemy_intel_ids.json", "Enemy Intel catalog", lambda data: [int(i) for i in data["ids"]], [])
# Which character speaks each voice line, in the order of the game's table.
VOICE_ID_TO_BUDDY_ID = _load(
    "buddy_voice_ids.json", "Character Voice catalog",
    lambda data: {int(voice): int(buddy) for buddy, voices in data["by_buddy"].items() for voice in voices}, {})
# The affection level a voice line needs; lines not listed are open from the start (all of them if the file cannot be read).
BUDDY_VOICE_FAVOR_GATES = _load(
    "buddy_voice_favor_gates.json", "Character Voice affection levels",
    lambda data: {int(voice): level for voice, level in data["voice_id_favor_lv"].items()}, {})


# Whether the glossary entry is open: never for locked-forever ones, else by its stage or because a story unlocked it.
def is_word_unlocked(entry_id: int, finished_nodes: set, story_unlocked: set) -> bool:
    if entry_id in WORLD_DICTIONARY_PERMALOCKED:
        return False
    node_id = WORLD_DICTIONARY_NODE_GATE.get(entry_id)
    return node_id is None or node_id in finished_nodes or entry_id in story_unlocked


# The glossary list sent at login: every entry as `glossary_entry` gives it.
# So the "new" dot is the same at login and after an unlock.
# The login list used to mark only story-unlocked entries, so the dot came and went with a relog.
def glossary_list(finished_nodes: set, story_unlocked: set, read: set) -> list:
    return [glossary_entry(entry_id, finished_nodes, story_unlocked, read) for entry_id in WORLD_DICTIONARY_IDS]


# One glossary entry: open ones the player has not read yet carry the "new" dot, like the other archive catalogs.
def glossary_entry(entry_id: int, finished_nodes: set, story_unlocked: set, read: set) -> dict:
    unlocked = is_word_unlocked(entry_id, finished_nodes, story_unlocked)
    return {"id": entry_id, "lock_state": not unlocked, "red_state": unlocked and entry_id not in read}


# The entries of a catalog that opens by story stage (album, story recaps), with the "new" dot on open unread ones.
def stage_gated_list(node_gates: dict, finished_nodes: set, read: set) -> list:
    entries = []
    for entry_id, node_id in node_gates.items():
        unlocked = node_id is None or node_id in finished_nodes
        entries.append({"id": entry_id, "lock_state": not unlocked, "red_state": unlocked and entry_id not in read})
    return entries


# The weapon pages: one for every weapon the player owns, by `weapon_ids`.
def weapon_list(weapon_ids: list, read: set) -> list:
    return [{"id": weapon_id, "red_state": weapon_id not in read} for weapon_id in sorted(set(weapon_ids))]


# The ancient mark pages: one for every mark the player has ever had, by `mark_ids`; a page is new until it was opened.
# The game shows a mark as "Not Obtained" unless its id is in this list.
def puzzle_list(mark_ids: list, read: set) -> list:
    return [{"id": mark_id, "red_state": mark_id not in read} for mark_id in sorted(set(mark_ids))]


# One enemy page; `locked` until the enemy was met.
def enemy_entry(enemy_id: int, locked: bool, new: bool) -> dict:
    return {"id": enemy_id, "lock": locked, "red_state": new, "self_score": dict(NO_ENEMY_SCORE),
            "gesture_type": NO_GESTURE, "scoretime": NEVER, "resettime_gesture": NEVER}


# All enemy pages, open for the enemies in `met`.
def enemy_list(met: set, read: set) -> list:
    return [enemy_entry(enemy_id, enemy_id not in met, enemy_id in met and enemy_id not in read) for enemy_id in ENEMY_INTEL_IDS]


# Character news: one page per character of `buddy_ids`, all open from the start.
def news_list(buddy_ids: list, read: set) -> list:
    return [{"id": buddy_id, "lock_state": False, "red_state": buddy_id not in read} for buddy_id in buddy_ids]


# The voice lines the player may hear. `affection_of` gives a character's affection level.
# It is asked once per character, because reading the level from the account costs a lookup.
def voice_list(read: set, affection_of) -> list:
    levels: dict[int, Optional[int]] = {}
    entries = []
    for voice_id, buddy_id in VOICE_ID_TO_BUDDY_ID.items():
        needed = BUDDY_VOICE_FAVOR_GATES.get(voice_id)
        if needed is not None:
            if buddy_id not in levels:
                levels[buddy_id] = affection_of(buddy_id)
            if levels[buddy_id] < needed:
                continue
        entries.append({"voice_id": voice_id, "is_read": voice_id in read})
    return entries
