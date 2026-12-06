# Who is friends with whom: requests, notes and the block list. Each change edits both accounts under the store's lock.

from typing import Optional
import clock
import state_store
from core import directory

# How another player stands to this one, in the game's FRIEND_STATE numbers:
APPLY = 0      # not friends: the game offers "add friend"
APPLIED = 1    # this player has asked them
FRIEND = 2     # friends

# The game's own limits (its system_commcfg table):
FRIEND_LIMIT = 50      # friends per account
BLOCK_LIMIT = 10       # blocked players per account
NOTE_MAX_LENGTH = 8    # characters in a note about a friend

# The answer's error numbers. Only 0 is in the game's error table, so a refusal shows no message.
OK = 0         # done
REFUSED = 1    # not done


# An account's saved data in the store's `data`, created if missing.
def _record(data: dict, account_id: str) -> dict:
    return data.setdefault(account_id, {})


# Whether the account record `record` blocks the player `uuid`.
def blocks(record: dict, uuid: int) -> bool:
    return int(uuid) in [int(blocked) for blocked in (record.get("friend_blacklist") or [])]


# Whether either side's friend list is full.
def _either_full(mine: dict, theirs: dict) -> bool:
    return len(mine.get("friend_list") or {}) >= FRIEND_LIMIT or len(theirs.get("friend_list") or {}) >= FRIEND_LIMIT


# Adds each to the other's friends and clears their requests. The caller holds the store's lock and saves.
def _make_friends(data: dict, first: str, second: str) -> None:
    now = int(clock.time())
    for account, other in ((first, second), (second, first)):
        other_key = str(directory.uuid_of(other))
        record = _record(data, account)
        record.setdefault("friend_list", {})[other_key] = now
        record.get("friend_apply_in", {}).pop(other_key, None)
        outgoing = [uuid for uuid in (record.get("friend_apply_out") or []) if str(uuid) != other_key]
        if "friend_apply_out" in record or outgoing:
            record["friend_apply_out"] = outgoing


# Asks `target` to be friends. Returns (error number, whether they are friends now: they had asked first).
# A blocked player is answered "sent" and nothing is saved, so that a block cannot be detected.
def apply(me: str, target: Optional[str]) -> tuple[int, bool]:
    if me == target or target is None:
        return REFUSED, False
    their_uuid, my_uuid = directory.uuid_of(target), directory.uuid_of(me)
    with state_store._lock:
        data = state_store._load_profiles()
        mine, theirs = _record(data, me), _record(data, target)
        if str(their_uuid) in (mine.get("friend_list") or {}):
            return OK, False
        if blocks(theirs, my_uuid) or blocks(mine, their_uuid):
            return OK, False
        if str(their_uuid) in (mine.get("friend_apply_in") or {}):
            if _either_full(mine, theirs):
                return REFUSED, False
            _make_friends(data, me, target)
            state_store._save_profiles(data)
            return OK, True
        theirs.setdefault("friend_apply_in", {})[str(my_uuid)] = int(clock.time())
        outgoing = list(mine.get("friend_apply_out") or [])
        if their_uuid not in outgoing:
            outgoing.append(their_uuid)
        mine["friend_apply_out"] = outgoing
        state_store._save_profiles(data)
    return OK, False


# Accepts `target`'s request. Accepting someone who never asked answers "success" and changes nothing.
def accept(me: str, target: Optional[str]) -> int:
    if target is None:
        return REFUSED
    their_key = str(directory.uuid_of(target))
    with state_store._lock:
        data = state_store._load_profiles()
        mine = _record(data, me)
        friends_already = their_key in (mine.get("friend_list") or {})
        if their_key not in (mine.get("friend_apply_in") or {}) and not friends_already:
            return OK
        if not friends_already and _either_full(mine, _record(data, target)):
            return REFUSED
        _make_friends(data, me, target)
        state_store._save_profiles(data)
    return OK


# Accepts every waiting request. Returns the ids (as saved, text) of all who had asked, even if a full list refused one.
def accept_all(me: str) -> list:
    with state_store._lock:
        data = state_store._load_profiles()
        applicants = list((_record(data, me).get("friend_apply_in") or {}).keys())
    for uuid in applicants:
        account = directory.account_by_uuid(uuid)
        if account:
            accept(me, account)
    return applicants


# Removes `me` from the outgoing requests of the account record `record`.
def _withdraw(record: dict, me: str) -> None:
    record["friend_apply_out"] = [uuid for uuid in (record.get("friend_apply_out") or []) if int(uuid) != directory.uuid_of(me)]


# Refuses one request. Returns the account that asked, or None if the id is unknown.
def refuse(me: str, their_uuid) -> Optional[str]:
    with state_store._lock:
        data = state_store._load_profiles()
        _record(data, me).get("friend_apply_in", {}).pop(str(their_uuid), None)
        account = directory.account_by_uuid(their_uuid)
        if account:
            _withdraw(_record(data, account), me)
        state_store._save_profiles(data)
    return account


# Refuses every waiting request. Returns the ids (text) of those who had asked.
def refuse_all(me: str) -> list:
    with state_store._lock:
        data = state_store._load_profiles()
        mine = _record(data, me)
        applicants = list((mine.get("friend_apply_in") or {}).keys())
        mine["friend_apply_in"] = {}
        for uuid in applicants:
            account = directory.account_by_uuid(uuid)
            if account:
                _withdraw(_record(data, account), me)
        state_store._save_profiles(data)
    return applicants


# Ends a friendship on both sides, with the notes about each other.
def delete(me: str, target: Optional[str]) -> int:
    if target is None:
        return REFUSED
    my_key, their_key = str(directory.uuid_of(me)), str(directory.uuid_of(target))
    with state_store._lock:
        data = state_store._load_profiles()
        for account, other_key in ((me, their_key), (target, my_key)):
            record = _record(data, account)
            record.get("friend_list", {}).pop(other_key, None)
            record.get("friend_notes", {}).pop(other_key, None)
        state_store._save_profiles(data)
    return OK


# Saves a note about a friend, cut to the game's length; no note saves an empty one.
def set_note(me: str, their_uuid, note) -> int:
    with state_store._lock:
        data = state_store._load_profiles()
        record = _record(data, me)
        if str(their_uuid) not in (record.get("friend_list") or {}):
            return REFUSED
        record.setdefault("friend_notes", {})[str(their_uuid)] = str(note or "")[:NOTE_MAX_LENGTH]
        state_store._save_profiles(data)
    return OK


# Blocks `target`, which also ends the friendship and drops the requests between the two.
# The newest block is listed first.
def block(me: str, target: Optional[str]) -> int:
    if target is None or target == me:
        return REFUSED
    their_uuid, my_uuid = directory.uuid_of(target), directory.uuid_of(me)
    with state_store._lock:
        data = state_store._load_profiles()
        mine = _record(data, me)
        blocked = [int(uuid) for uuid in (mine.get("friend_blacklist") or [])]
        if their_uuid not in blocked:
            if len(blocked) >= BLOCK_LIMIT:
                return REFUSED
            blocked.insert(0, their_uuid)
        mine["friend_blacklist"] = blocked
        mine.get("friend_list", {}).pop(str(their_uuid), None)
        mine.get("friend_apply_in", {}).pop(str(their_uuid), None)
        theirs = _record(data, target)
        theirs.get("friend_list", {}).pop(str(my_uuid), None)
        theirs.get("friend_apply_in", {}).pop(str(my_uuid), None)
        _withdraw(theirs, me)
        state_store._save_profiles(data)
    return OK


# Takes a player off the block list.
def unblock(me: str, their_uuid) -> int:
    with state_store._lock:
        data = state_store._load_profiles()
        record = _record(data, me)
        record["friend_blacklist"] = [int(uuid) for uuid in (record.get("friend_blacklist") or []) if int(uuid) != int(their_uuid)]
        state_store._save_profiles(data)
    return OK
