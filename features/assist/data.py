# The support character table and the values the game's own enums give.

import os

import gamedata

PATH = os.path.join(gamedata.DATA_DIR, "assist_pool.json")    # the support character rules
_TABLE = gamedata.read_json(PATH)    # a missing table stops the server at startup

ELEMENTS = _TABLE["elements"]    # the elements, one tab each on the support screen
CHARACTER_ELEMENT = {int(k): v for k, v in _TABLE["buddy_element"].items()}    # which tab a character is under
PER_ELEMENT = _TABLE["push_number"]             # most characters listed under one element
FRIENDS_PER_ELEMENT = _TABLE["friend_number"]   # most of those that can be friends' characters
DAILY_BORROWS = _TABLE["stranger_help_cnt"]     # borrows allowed per day; the table names it for strangers
FRIEND_AWARD = _TABLE["friend_help_award"]      # Mutual Aid Points the owner earns when a friend borrows
STRANGER_AWARD = _TABLE["stranger_help_award"]  # the points when someone else borrows
DAILY_POINT_LIMIT = _TABLE["friend_point_limit"]    # most points an owner earns in one day
SUPPORT_STAGES = frozenset(int(p) for p in _TABLE["assist_points"])    # the stages that allow a support character
# How far a borrowed character is lowered for the borrower, in bands by the borrower's Seer level, lowest first.
LEVEL_BANDS = sorted(_TABLE["correction"], key=lambda band: band["min_level"])
# Skill id -> the breakthrough each skill level needs.
SKILL_BREAKTHROUGHS = {int(k): v for k, v in _TABLE["skill_need_break"].items()}

TOP_TALENT_LEVEL = 5       # the highest talent level; a character has one fewer than its breakthrough
MUTUAL_AID_ITEM = 30       # the item id of Mutual Aid Points
BORROWED_MEMBER = 3        # the game's team member type for a borrowed character (TEAM_BUDDY_TYPE.HELP_FIGHT)
FRIEND_ROW = 1             # the game's support row type for a friend's character (ASSIST_BUDDY_TYPE.FRIEND)
LENT_ACHIEVEMENTS = {1089}    # the achievement condition counting how often your characters are borrowed
