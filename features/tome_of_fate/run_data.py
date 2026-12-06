# Tables used during a Tome of Fate run: word segments ("equations"), each sect's stage skill and the cards' rooms.

import gamedata


_segments = gamedata.read_data_or_warn("curse_equation.json", "Tome of Fate segment choice disabled", flush=True)    # the segment tables
# Segment id -> its branches ("BranchList") and the sects it belongs to.
SEGMENTS = {int(key): row for key, row in _segments["equation"].items()} if _segments else {}
# Offer group id -> the segments it offers, how many, and how often the offer can be redrawn.
SEGMENT_GROUPS = {int(key): row for key, row in _segments["equation_group"].items()} if _segments else {}
# Branch id -> its levels, each needing a number of word fragments from some sects.
SEGMENT_BRANCHES = {int(key): rows for key, rows in _segments["equation_branch"].items()} if _segments else {}

_sects = gamedata.read_data_or_warn("curse_sect_skill.json", "Tome of Fate stage skills disabled", flush=True)    # each sect's skill
SECT_SKILLS = {int(key): int(skill) for key, skill in _sects["sects"].items()} if _sects else {}    # sect -> skill id

_rooms = gamedata.read_data_or_warn("curse_fight_room.json", "battle cards will have no rooms", flush=True)    # the card room groups
# Card room group -> its rooms and the weight each is picked with.
CARD_ROOM_GROUPS = _rooms["groups"] if _rooms else {}

# How an offer group picks segments, from the table's "DropType".
RANDOM_OFFER = 1    # some drawn from a pool, which can be redrawn
FIXED_OFFER = 2     # a fixed list; the one made only of a sect's segments is that sect's opening offer
REFRESH_REFUSED = 2    # the answer when an offer cannot be redrawn
OFFER_SEGMENTS = True    # whether a run offers its opening segments; off disables them without other changes
ACTIVATED_ACHIEVEMENTS = {1154}    # the achievement condition counting segments activated
UPGRADED_ACHIEVEMENTS = {1155}     # the one counting segment upgrades
RING_CLEARED_ACHIEVEMENTS = {1024}    # "pass a stage" goals, checked again when a ring is completed
