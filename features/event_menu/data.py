# The event menu's activities and how long they stay open.

import os

import gamedata

ACTIVITIES_PATH = os.path.join(gamedata.DATA_DIR, "routine_activity_ids.json")    # the activities shown
# Every activity is kept open by showing it as ending about this many days from now.
OPEN_DAYS = 999
# Activity -> how many days it lasts in the game's table.
# The game adds that to the opening time it is sent, so these are sent an opening time this far before the end.
# Only the New Guild Leader Privileges (3) has one.
LENGTHS = {3: 8}
# The modes the main screen always shows as open, in the game's activity type numbers:
CHARACTER_TUTORIAL_MODE = {"acty_type": 3, "acty_id": 0}    # character tutorials
TOME_OF_FATE_MODE = {"acty_type": 5, "acty_id": 1}          # the Tome of Fate, activity 1


# The activities shown in the event menu, or none if the table cannot be read.
def load_activities() -> list:
    try:
        return [int(activity) for activity in gamedata.read_json(ACTIVITIES_PATH)["ids"]]
    except Exception as error:
        print(f"[gate] WARNING: could not load {ACTIVITIES_PATH}: {error}; event menu catalog will be empty")
        return []


ACTIVITIES = load_activities()    # the activities shown
