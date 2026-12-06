# Private chat history between friends, kept in one file shared by all pairs.

import json
import os
import threading
from typing import Optional

import clock
import gamedata
import state_store
from core import directory

# Where the history is saved: next to the server's other account files, in the gate folder.
PATH = os.path.join(os.path.dirname(gamedata.DATA_DIR), "friend_chat_store.json")
# Messages kept per pair of friends.
HISTORY_LENGTH = 200
# Messages in a history page when the game does not say how many.
PAGE_LENGTH = 20
# The message kind the game uses for plain text.
TEXT_MESSAGE = 0
# Only one connection may rewrite the file at a time.
_lock = threading.Lock()


# The key of a pair of players, the same whichever of them is asking.
def _pair(first_uuid: int, second_uuid: int) -> str:
    low, high = sorted((int(first_uuid), int(second_uuid)))
    return "%d:%d" % (low, high)


# The whole history file; empty if it is missing or unreadable.
def _read_all() -> dict:
    try:
        return gamedata.read_json(PATH)
    except (FileNotFoundError, ValueError):
        return {}


# Saves a message to a friend. Returns its saved record, or None if `target` is not a friend.
def send(me: str, target, text) -> Optional[dict]:
    if target is None or str(directory.uuid_of(target)) not in (state_store.load_profile(me).get("friend_list") or {}):
        return None
    key = _pair(directory.uuid_of(me), directory.uuid_of(target))
    with _lock:
        data = _read_all()
        history = data.setdefault(key, [])
        next_number = history[-1]["idx"] + 1 if history else 1    # messages are numbered from 1 within a pair
        record = {"from": directory.uuid_of(me), "msg": str(text), "t": int(clock.time()), "idx": next_number}
        history.append(record)
        del history[:-HISTORY_LENGTH]
        temporary = PATH + ".tmp"    # replaced in one step, so a crash cannot leave half a file
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(data, handle, separators=(",", ":"))
        os.replace(temporary, PATH)
    return record


# A saved message as the game receives it.
def message(sender_uuid: int, text: str, sent_at: int, number: int) -> dict:
    return {"uuid": sender_uuid, "msg": {"type": TEXT_MESSAGE, "msg": text}, "send_time": sent_at, "idx": number}


# One page of the history with a player: the last `limit` messages, up to number `newest` if the game gives one.
def history_page(me: str, their_uuid: int, newest: Optional[int], limit: int) -> list:
    key = _pair(directory.uuid_of(me), their_uuid)
    with _lock:
        history = list(_read_all().get(key) or [])
    if newest is not None:
        history = [record for record in history if record["idx"] <= int(newest)]
    return [message(record["from"], record["msg"], record["t"], record["idx"])
            for record in history[-int(limit or PAGE_LENGTH):]]
