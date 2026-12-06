# What is on a player card: which titles and cards a player owns, the support slots, and the card as the game receives it.

from typing import Optional
import calendar

import gamedata
from features.achievements import rules as achievements

# Every title id of the game, from its item tables. Titles given by achievements are owned only once earned.
TITLE_IDS = gamedata.table("title_ids")
# Every business card id, from the same tables; cards given by achievements work the same way.
BUSINESS_CARD_IDS = gamedata.table("business_card_ids")

# The title a new account wears: a plain one, so the card does not show 910000, the game's empty placeholder.
DEFAULT_WORN_TITLE = 910001
# "No title worn", as saved after taking one off.
NO_TITLE = 0
# "No business card": only sent if the player owns none.
NO_CARD = 0
# How the title list marks the worn title and the others, as the game reads it.
TITLE_WORN = 1
TITLE_NOT_WORN = 0    # the game shows the entry marked 1 as worn, every other as not
# The server does not record when a title was earned.
NO_CREATE_TIME = 0
# Support characters shown on the card. The game draws one slot per list entry and has 3, so the list always has at least 3.
ASSIST_SLOT_COUNT = 3
# Support slots are numbered from 1 in the game's messages.
FIRST_ASSIST_SLOT = 1
# "No character": an empty support slot.
EMPTY_SLOT = 0
# The achievement that asks for a support character to be set.
ASSIST_ACHIEVEMENT = 1090
# The main-screen character of a player who never chose one: Zero, the first character everyone has. 0 would show nothing.
DEFAULT_BOARD_BUDDY = 1001001
# "The default card background": the server has no other.
DEFAULT_BOARD_BACKGROUND = 0
# "No account deletion pending": deleting accounts is not supported.
NO_DELETION_TIMER = 0
# "Not set" for a birthday part or an avatar. For the birthday, the game then shows its "set birthday" button.
NOT_SET = 0
# Any leap year, used to check a birthday, so that 29 February is accepted.
ANY_LEAP_YEAR = 2024

# The error number for success, from the game's error table.
OK = 0
# "Not a date". Not in the game's error table, so the game only sees a failure.
INVALID_BIRTHDAY = 1


# Whether (`month`, `day`) is a date that exists in some year.
def is_valid_birthday(month: int, day: int) -> bool:
    return 1 <= month <= 12 and 1 <= day <= calendar.monthrange(ANY_LEAP_YEAR, month)[1]


# A copy of the support slots with `buddy_id` in slot number `slot` (from 1).
# The list is padded to the slots the game draws, or further for a higher slot number, so no entry moves.
def with_assist(slots: list, slot: int, buddy_id: int) -> list:
    result = list(slots)
    wanted_length = max(ASSIST_SLOT_COUNT, slot)
    result += [EMPTY_SLOT] * (wanted_length - len(result))
    result[slot - 1] = buddy_id
    return result


# The titles the account owns. Read from its achievements on each call, so a new reward appears at once.
def owned_titles(account_id: str) -> list[int]:
    return achievements.owned_titles(achievements.load(account_id), TITLE_IDS)


# The business cards the account owns, read the same way.
def owned_cards(account_id: str) -> list[int]:
    return achievements.owned_cards(achievements.load(account_id), BUSINESS_CARD_IDS)


# The title list as the game receives it, and the worn title; `owned` is the account's titles.
# A saved title the player does not own counts as none, so the card never shows one.
def title_list(owned: list[int], profile: dict) -> tuple[dict, int]:
    worn = profile.get("worn_title", DEFAULT_WORN_TITLE)
    if worn not in owned:
        worn = NO_TITLE
    entries = [{"id": title, "create_time": NO_CREATE_TIME, "status": TITLE_WORN if title == worn else TITLE_NOT_WORN} for title in owned]
    return {"titles": entries}, worn


# The owned business cards and the one in use. A saved card that is not owned is replaced by the first owned one.
def business_cards(owned: list[int], profile: dict) -> dict:
    first = owned[0] if owned else NO_CARD
    using = profile.get("using_card", first)
    if using not in owned:
        using = first
    return {"business_cards": owned, "using": using}


# The characters shown on the card: all of them or a chosen list, and the support slots.
def shown_characters(profile: dict) -> dict:
    return {
        "show_all_buddy": profile.get("show_all_buddy", True),
        "assist_buddy_list": profile.get("assist_buddy_list") or [EMPTY_SLOT] * ASSIST_SLOT_COUNT,
        "appoint_buddy_list": profile.get("appoint_buddy_list", []),
    }


# The player's own details as the game receives them at login, from the account's `profile`.
def player_info(profile: dict) -> dict:
    return {
        "birth_month": int(profile.get("birth_month") or NOT_SET),
        "birth_day": int(profile.get("birth_day") or NOT_SET),
        "quotation": profile.get("quotation", ""),
        "face_id": profile.get("face_id", NOT_SET),
        "rename_cnt": int(profile.get("rename_cnt") or 0),    # how often the player has renamed; none for a new account
        "board_id": profile.get("board_id") or DEFAULT_BOARD_BUDDY,
        "board_background": DEFAULT_BOARD_BACKGROUND,
        "del_player_timer": NO_DELETION_TIMER,
    }


# The longest name the server saves. The game's own rename box stops at 9 characters; this is only a backstop.
MAX_NAME_LENGTH = 24
FIRST_PRINTABLE = 32    # character codes below this are control characters, which a name may not contain


# A name as saved: outer spaces removed and inner runs of spaces made one.
def tidy_name(text: Optional[str]) -> str:
    return " ".join(str(text or "").split())


# Whether a tidied name may be saved: not empty, not too long and without control characters.
def is_valid_name(name: str) -> bool:
    return bool(name) and len(name) <= MAX_NAME_LENGTH and all(ord(letter) >= FIRST_PRINTABLE for letter in name)
