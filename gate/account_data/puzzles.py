# The ancient marks (puzzles) of an account and their schemes.

import time

from saved_fields import SavedIds, SavedRecord
from account_data.base import _load_profiles, _lock, _save_profiles


# The lowest and the highest item id of an ancient mark, 980000 to 989999.
# An item in this range is a mark, so it is taken out of the bag and made into a mark piece.
PUZZLE_ID_MIN, PUZZLE_ID_MAX = 980000, 989999


# A separate copy of the account's ancient mark pieces, by uuid; nothing changes until a piece is updated.
get_puzzles = SavedRecord("puzzles").deep_copy
# Records that the account opened a mark's Archive page; it saves every time, as read marks do.
mark_puzzle_read = SavedIds("puzzle_archive_read_ids").mark
# The ids of the marks whose Archive page the account opened, as a new list.
get_puzzle_read_ids = SavedIds("puzzle_archive_read_ids").listed


# Adds the ids of the marks the account holds now, and `extra`, to the account's list of marks it has ever had.
# Holding counts too, so an account from before the list was kept is complete once it has been through here.
# `acct` is the account's saved record; the caller saves it.
def _record_obtained(acct: dict, extra: list) -> None:
    held = {int(piece["id"]) for piece in (acct.get("puzzles") or {}).values()}
    acct["puzzle_archive_ids"] = sorted(set(acct.get("puzzle_archive_ids") or []) | held | {int(i) for i in extra})


# The ids of the marks the account has ever had, for the Archive: the saved list plus the marks it holds now.
# A mark that was taken apart still counts as obtained, which is why the list is kept apart from the marks themselves.
def get_puzzle_archive_ids(account_id: str) -> list:
    with _lock:
        acct = _load_profiles().get(str(account_id)) or {}
        held = {int(piece["id"]) for piece in (acct.get("puzzles") or {}).values()}
        return sorted(set(acct.get("puzzle_archive_ids") or []) | held)


# Gives the account new mark pieces; `pieces` lists the item id, the quality and the attribute list of each.
# Every piece gets the next uuid, no rotation, no position and no hero.
# Returns copies of the new pieces.
def add_puzzles(account_id: str, pieces: list) -> list:
    account_id = str(account_id)
    now = int(time.time())
    created = []
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        bag = acct.setdefault("puzzles", {})
        _record_obtained(acct, [item_id for item_id, _quality, _attrs in pieces])
        for item_id, quality, attr_list in pieces:
            uuid = int(acct.get("next_puzzle_uuid", 1))
            acct["next_puzzle_uuid"] = uuid + 1
            piece = {"uuid": uuid, "id": int(item_id), "quality": int(quality), "create_time": now,
                     "rotate_count": 0, "position": [], "attr_list": [int(a) for a in attr_list], "buddy_id": 0}
            bag[str(uuid)] = piece
            created.append(dict(piece))
        _save_profiles(data)
    return created


# Sets the fields of the pieces named in `fields_by_uuid`, a table from uuid to the fields to set.
# An unknown uuid is skipped, and nothing is saved when no piece changed.
# Returns copies of the changed pieces.
def update_puzzles(account_id: str, fields_by_uuid: dict) -> list:
    account_id = str(account_id)
    changed = []
    with _lock:
        data = _load_profiles()
        bag = (data.get(account_id) or {}).get("puzzles") or {}
        for uuid, fields in fields_by_uuid.items():
            piece = bag.get(str(uuid))
            if piece is not None:
                piece.update(fields)
                changed.append(dict(piece))
        if changed:
            _save_profiles(data)
    return changed


# Deletes the pieces with the uuids in `uuids` and returns the removed ones.
# An unknown uuid is skipped, and nothing is saved when no piece was removed.
def delete_puzzles(account_id: str, uuids: list) -> list:
    account_id = str(account_id)
    removed = []
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        bag = acct.get("puzzles") or {}
        if any(str(uuid) in bag for uuid in uuids):
            _record_obtained(acct, [])
        for uuid in uuids:
            piece = bag.pop(str(uuid), None)
            if piece is not None:
                removed.append(piece)
        if removed:
            _save_profiles(data)
    return removed


# Counts one more mark upgrade for the account and returns the new count.
def bump_puzzle_upgrades(account_id: str) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        acct["puzzle_upgrade_count"] = int(acct.get("puzzle_upgrade_count", 0)) + 1
        _save_profiles(data)
        return acct["puzzle_upgrade_count"]


# How many mark upgrades the account has made so far.
def get_puzzle_upgrade_count(account_id: str) -> int:
    account_id = str(account_id)
    with _lock:
        return int((_load_profiles().get(account_id) or {}).get("puzzle_upgrade_count", 0))


# A separate copy of the account's saved mark schemes; nothing changes until a scheme is set.
get_puzzle_schemes = SavedRecord("puzzle_schemes").deep_copy


# Saves the mark scheme `scheme` under its own id, which is 0 when it has none.
# It replaces an earlier scheme with the same id.
def set_puzzle_scheme(account_id: str, scheme: dict) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        data.setdefault(account_id, {}).setdefault("puzzle_schemes", {})[str(int(scheme.get("id", 0)))] = scheme
        _save_profiles(data)


# Takes the marks that wait for the account and returns their item ids, one for each mark.
# Waiting marks are the pending list and any bag items in the mark id range, which are taken out of the bag.
# The pending list is cleared, so a mark is handed over only once.
def take_pending_puzzles(account_id: str) -> list:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id)
        if not acct:
            return []
        out = []
        for key, cnt in list((acct.get("pending_puzzles") or {}).items()):
            out += [int(key)] * int(cnt)
        for key in [k for k in (acct.get("bag_items") or {}) if PUZZLE_ID_MIN <= int(k) <= PUZZLE_ID_MAX]:
            row = acct["bag_items"].pop(key)
            out += [int(key)] * int(row["count"] if isinstance(row, dict) else row)
        if out or acct.get("pending_puzzles"):
            acct["pending_puzzles"] = {}
            _save_profiles(data)
        return out
