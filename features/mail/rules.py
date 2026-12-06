# Which mails a player has, how their items are claimed, and when the birthday mail is due.

import calendar
import os
import time
from typing import NotRequired, Optional, TypedDict

import gamedata
import state_store

# The game's mail data, copied from the game's own tables.
_DATA = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "mail_templates.json"))
# The game's mail table: number -> texts, items, lifetime. The numbers are text here only because the data file is JSON.
TEMPLATES = _DATA["templates"]
# The mail sent on a player's birthday: the number the game's own "BrithMail" setting gives (9, "Happy Birthday, Seer!").
BIRTHDAY_TEMPLATE = int(_DATA["birthday_template"])
# The mail that carries items a full bag could not take: 6 is "Insufficient Warehouse Space" in the game's mail table.
WAREHOUSE_FULL_TEMPLATE = 6

# The language every mail has text in, used when the player's language is missing.
DEFAULT_LANGUAGE = "EN"
# A player's mails are numbered from here, counting up.
FIRST_MAIL_ID = 1
# What a request without a mail number reads as: 0, below the first real number, so it matches no mail.
NO_MAIL_ID = 0
# A birthday on this (month, day) does not exist in most years.
LEAP_DAY = (2, 29)
# The day of February that stands in for it in those years: 28, the month's last day.
LEAP_DAY_STAND_IN = 28

# The error number for success, from the game's error table.
OK = 0
# "No such mail". Not in the game's error table: the game only sees a failure (any number but 0) and shows no message.
NOT_FOUND = 1

# Items to give a player: (item id from the game's item tables, how many).
Items = list[tuple[int, int]]


# One mail as it is saved in the player's account.
class Mail(TypedDict):
    uuid: int                             # the mail's number in this player's box; the game asks for a mail by it
    template: int                         # its row in the game's mail table, which supplies texts, items and lifetime
    create_time: int                      # when it was sent (Unix seconds): the game shows it, and expiry counts from it
    read: bool                            # opened, so its items have been given
    important: bool                       # starred by the player, so "delete read" keeps it
    attachments: NotRequired[list]        # [item id, count] pairs used instead of the template's items (full-bag mail)
    deleted: NotRequired[bool]            # removed by "delete read": stays in the save but is never shown again


# The text in `language`, or else in English, from a mail text stored once per language.
def _text(translations: dict, language: str) -> str:
    return translations.get(language) or translations.get(DEFAULT_LANGUAGE) or ""


# All of the account's mails, hidden ones too.
# The list is new but the mails in it are the saved ones: call _save after changing one.
def _saved_mails(account_id: str) -> list[Mail]:
    return list(state_store.load_profile(account_id).get("mails") or [])


# Writes the mail list, with any `profile_fields` in the same write, so a mail and the note that it was sent are saved together.
def _save(account_id: str, mails: list[Mail], **profile_fields) -> None:
    state_store.update_profile(account_id, mails=mails, **profile_fields)


# Whether the player can see `mail` at time `now`: not deleted, not expired, template still there.
# Checked on use, so expiry needs no timer.
def _is_visible(mail: Mail, now: int) -> bool:
    template = TEMPLATES.get(str(mail["template"]))
    if not template or mail.get("deleted"):
        return False
    return not (template["duration"] and mail["create_time"] + template["duration"] <= now)


# The visible mail numbered `uuid`, or None. Hidden mails count as missing, so no request can act on them.
def _find(mails: list[Mail], uuid: int, now: int) -> Optional[Mail]:
    return next((mail for mail in mails if mail["uuid"] == uuid and _is_visible(mail, now)), None)


# The items in `mail`: its own list if it has one (the full-bag mail, whose items differ each time), else its template's.
def _attachments(mail: Mail) -> Items:
    own = mail.get("attachments")
    items = own if own is not None else TEMPLATES[str(mail["template"])]["attachments"]
    return [(item_id, count) for item_id, count in items]


# `mail` in the form the game expects, in `language`. Texts are filled in here, not saved, so a saved mail works in any language.
def render(mail: Mail, language: str = DEFAULT_LANGUAGE) -> dict:
    template = TEMPLATES[str(mail["template"])]
    created = mail["create_time"]
    return {
        "uuid": mail["uuid"],
        "title": _text(template["title"], language),
        "content": _text(template["content"], language),
        "important": bool(mail.get("important")),
        "read": bool(mail.get("read")),
        "create_time": created,
        "duration": template["duration"],
        "sender": _text(template["sender"], language),
        "attachment": [{"id": item_id, "count": count, "create_time": created} for item_id, count in _attachments(mail)],
        "face_id": template["face_id"],
        "honorific_name": _text(template["honorific"], language),
    }


# The account's whole mailbox at time `now` as the game expects it, without the mails the player can no longer see.
def list_payload(account_id: str, now: int, language: str = DEFAULT_LANGUAGE) -> dict:
    return {"mail_list": [render(mail, language) for mail in _saved_mails(account_id) if _is_visible(mail, now)]}


# Adds the mail `template_id` to the account; `attachments` replaces its items, and `profile_fields` are saved with it.
# Returns it, or None for an unknown template. It does not tell the game: the server side decides when to.
def send_template(account_id: str, template_id: int, now: int, attachments: Optional[Items] = None, **profile_fields) -> Optional[Mail]:
    if str(template_id) not in TEMPLATES:
        return None
    profile = state_store.load_profile(account_id)
    mails = list(profile.get("mails") or [])
    uuid = int(profile.get("next_mail_uuid") or FIRST_MAIL_ID)
    mail = {"uuid": uuid, "template": int(template_id), "create_time": int(now), "read": False, "important": False}
    if attachments is not None:
        mail["attachments"] = [[int(item_id), int(count)] for item_id, count in attachments]
    mails.append(mail)
    _save(account_id, mails, next_mail_uuid=uuid + 1, **profile_fields)
    return mail


# Opens the mail `uuid`; returns (error number, items). Items come only the first time, so asking again cannot duplicate them.
# They are returned, not given, so these rules never touch the bag.
def read(account_id: str, uuid: int, now: int) -> tuple[int, Items]:
    mails = _saved_mails(account_id)
    mail = _find(mails, uuid, now)
    if mail is None:
        return NOT_FOUND, []
    if mail.get("read"):
        return OK, []
    mail["read"] = True
    items = _attachments(mail)
    _save(account_id, mails)
    return OK, items


# The items read() would give for this mail, without opening it, so that bag space can be checked first.
def pending_attachments(account_id: str, uuid: int, now: int) -> Items:
    mail = _find(_saved_mails(account_id), uuid, now)
    if mail is None or mail.get("read"):
        return []
    return _attachments(mail)


# Stars or unstars the mail `uuid`; returns (error number, whether it is starred now), which the game needs to update its screen.
def toggle_important(account_id: str, uuid: int, now: int) -> tuple[int, bool]:
    mails = _saved_mails(account_id)
    mail = _find(mails, uuid, now)
    if mail is None:
        return NOT_FOUND, False
    mail["important"] = not mail.get("important")
    _save(account_id, mails)
    return OK, mail["important"]


# Hides every read mail that is not starred and returns their numbers.
# Starred mails are protected; unread ones may still hold items.
def delete_read(account_id: str, now: int) -> list[int]:
    mails = _saved_mails(account_id)
    deleted = [mail["uuid"] for mail in mails if _is_visible(mail, now) and mail.get("read") and not mail.get("important")]
    if deleted:
        for mail in mails:
            if mail["uuid"] in deleted:
                mail["deleted"] = True
        _save(account_id, mails)
    return deleted


# Opens those of the mails `uuids` that are unread and hold items; returns (their numbers, all the items).
# Mails without items stay unread. Saves once, after the last one.
def claim_all(account_id: str, uuids: list[int], now: int) -> tuple[list[int], Items]:
    mails = _saved_mails(account_id)
    claimed, items = [], []
    for uuid in uuids:
        mail = _find(mails, uuid, now)
        if mail is None or mail.get("read"):
            continue
        attachments = _attachments(mail)
        if attachments:
            mail["read"] = True
            claimed.append(uuid)
            items.extend(attachments)
    if claimed:
        _save(account_id, mails)
    return claimed, items


# Whether the date `today` is the birthday `month`/`day` (0 = none set). `today` is passed in so tests can choose any date.
def is_birthday(month: int, day: int, today: time.struct_time) -> bool:
    if not month or not day:
        return False
    if (month, day) == LEAP_DAY and not calendar.isleap(today.tm_year):
        day = LEAP_DAY_STAND_IN
    return (today.tm_mon, today.tm_mday) == (month, day)


# Sends the birthday mail if today is the birthday; returns it, or None.
# The year is saved with the mail, so it goes out once a year however often this runs.
def send_birthday_if_due(account_id: str, now: int, today: time.struct_time) -> Optional[Mail]:
    profile = state_store.load_profile(account_id)
    if not is_birthday(int(profile.get("birth_month") or 0), int(profile.get("birth_day") or 0), today):
        return None
    if int(profile.get("birthday_mail_year") or 0) == today.tm_year:
        return None
    return send_template(account_id, BIRTHDAY_TEMPLATE, now, birthday_mail_year=today.tm_year)
