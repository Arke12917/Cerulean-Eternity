# The Tome of Fate Course, weekly task and album tables.

import gamedata


_course = gamedata.read_data_or_warn("curse_course.json", "Tome of Fate Course track will be empty")    # the Course table
# The Course chapters in screen order, each with the node that must be claimed before it opens.
CHAPTERS = _course["chapters"] if _course else []
# Node id -> its chapter, the Seer level it needs, and the condition and node that unlock it.
NODES = {int(node["id"]): node for node in _course["nodes"]} if _course else {}
# Every Course node pays the same reward, as (item, count, limit) rows; the server does not use the limit.
NODE_REWARD = _course["award_items"] if _course else []

_album = gamedata.read_data_or_warn("curse_illustrated_ids.json", "Tome of Fate Illustrated categories will be empty")    # sections
ALBUM_CATEGORIES = _album["categories"] if _album else []    # the album's four sections, each with its type

_weekly = gamedata.read_data_or_warn("curse_week_tasks.json", "Tome of Fate weekly task list will be empty")    # weekly tasks
# Task id -> the action it counts ("kind"), how often it must happen in a week, and its reward.
WEEKLY_TASKS = {int(task["id"]): task for task in _weekly["tasks"]} if _weekly else {}

_album_tasks = gamedata.read_data_or_warn("curse_illustrated_tasks.json", "Tome of Fate compendium reward lists will be empty")    # tasks
# Task id -> the album section it counts and how many entries it needs.
ALBUM_TASKS = {int(task["id"]): task for task in _album_tasks["tasks"]} if _album_tasks else {}
# Every album task pays the same reward, as (item, count).
ALBUM_TASK_REWARD = [tuple(item) for item in _album_tasks["award_items"]] if _album_tasks else []

# The album sections, from the game's CURSE_ILLUSTRATED_TYPE list.
SECT, ORNAMENT, EVENT, EQUATION = 1, 2, 3, 4    # word fragments, rare treasures, events and segments
ALBUM_TYPES = (SECT, ORNAMENT, EVENT, EQUATION)    # all sections, whose counts the album tasks read
# The actions weekly tasks count, named as in the weekly table.
CHEST_OPENED = "chest_opened"                    # a Chest of Fate was opened
FLOOR_CLEARED = "floor_clear"                    # a floor was cleared
CARD_COMPLETED = "battle_card_complete"          # a battle's task card was completed
ALBUM_ACHIEVEMENTS = {1118}    # the achievement condition counting album entries
