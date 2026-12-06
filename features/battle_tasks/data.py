# The battle tasks a fight shows: each floor's chain of tasks, which task a story node has active, and what completes a task.
# A file that cannot be read leaves its tasks out, and says what stops working.

import os

import gamedata

_EVENTS_DIR = os.path.join(gamedata.DATA_DIR, "room_events")    # the room tables, which hold each chapter's tasks

# Floor -> its chain of tasks in order, each a dict with its id, description and the room it belongs to.
# Chapter 1's chains are read first, and chapters 2 and 3 add theirs by `_add_chapter_tasks`.
BATTLE_TASKS_BY_FLOOR = {}
try:
    BATTLE_TASKS_BY_FLOOR = {int(floor): chain for floor, chain in
                             gamedata.read_json(os.path.join(_EVENTS_DIR, "chapter1_battle_tasks.json")).items()}
except Exception as error:
    print(f"[fs] WARNING: could not load {os.path.join(_EVENTS_DIR, 'chapter1_battle_tasks.json')}: {error}; "
          f"battle_task banner will fall back to the floor-1011 default")


# Adds a chapter's task chains to BATTLE_TASKS_BY_FLOOR and returns its table of node -> the task active in it.
# `label` names the chapter in messages and `lost` says what stops working when the file cannot be read.
def _add_chapter_tasks(file_name: str, label: str, lost: str) -> dict:
    path = os.path.join(_EVENTS_DIR, file_name)
    active = {}
    try:
        raw = gamedata.read_json(path)
        added = 0
        for key, chain in raw.items():
            if key.startswith("_") or key == "node_active_task":
                continue
            BATTLE_TASKS_BY_FLOOR[int(key)] = chain
            added += 1
        active.update({int(node): int(task) for node, task in (raw.get("node_active_task") or {}).items()})
        print(f"[fs] STARTUP: merged {added} {label} battle-task chains "
              f"({len(active)} node->active-task entries) from {path}")
    except Exception as error:
        print(f"[fs] WARNING: could not load {path}: {error}; {lost}")
    return active


# Chapter 2: node -> the task active in it, so the battle task banner shows it.
CH2_NODE_ACTIVE_TASK = _add_chapter_tasks("chapter2_battle_tasks.json", "Chapter 2", "Chapter 2 nav banner will stay blank")
# Chapter 3: node -> the task active in it, the same as chapter 2's.
CH3_NODE_ACTIVE_TASK = _add_chapter_tasks("chapter3_battle_tasks.json", "Chapter 3", "Chapter 3 nav banner will fall back to the ch1 default")

# Floor -> task -> the event that completes it ("fight_end" in a room or "story_end" of a story), as the real game reports it.
BATTLE_TASK_COMPLETION_TRIGGERS = gamedata.table("battle_task_completion_triggers")
