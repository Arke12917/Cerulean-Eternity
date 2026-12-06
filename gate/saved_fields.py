# Kinds of saved account data.  An object stands for one key of an account's profile; its methods read or change that key.

import json

import account_store


# One named entry in every account's save.
# An object per entry, so declaring a saved list takes one line instead of its own functions.
class SavedField:
    # `key` is the entry's name in the save: the only thing that differs between entries of one kind.
    def __init__(self, key: str) -> None:
        self.key = key    # the name this data has in the account's save file

    # The account's stored value, or None. Takes no lock itself: callers hold the store lock while they copy the value.
    def _value(self, account_id: str):
        data = account_store.profiles_view()
        return (data.get(str(account_id)) or {}).get(self.key)


# A list of ids, such as finished tutorials or claimed rewards.
class SavedIds(SavedField):
    # The account's ids as a new list, so a caller changing it cannot change the save.
    def listed(self, account_id: str) -> list:
        with account_store.LOCK:
            return list(self._value(account_id) or [])

    # The same ids as a set, for callers that ask whether one is in it.
    def as_set(self, account_id: str) -> set:
        with account_store.LOCK:
            return set(self._value(account_id) or [])

    # Adds the id `value` as a whole number and saves only if it is new, so claiming a reward twice changes nothing.
    def claim(self, account_id: str, value) -> None:
        account_id = str(account_id)
        with account_store.LOCK:
            data = account_store.profiles_view()
            record = data.setdefault(account_id, {})
            ids = set(record.get(self.key) or [])
            if int(value) not in ids:
                ids.add(int(value))
                record[self.key] = sorted(ids)
                data._commit()

    # Adds `value` exactly as given and saves every time; used for "read" marks.
    # Separate from claim() because the two save differently.
    def mark(self, account_id: str, value: int) -> None:
        account_id = str(account_id)
        with account_store.LOCK:
            data = account_store.profiles_view()
            record = data.setdefault(account_id, {})
            ids = set(record.get(self.key) or [])
            ids.add(value)
            record[self.key] = sorted(ids)
            data._commit()


# A saved table keyed by name or id, such as progress per stage.
class SavedDict(SavedField):
    # A copy of the account's table. Adding or removing keys leaves the save alone, but the values inside are the saved ones.
    def shallow_copy(self, account_id: str) -> dict:
        with account_store.LOCK:
            return dict(self._value(account_id) or {})


# A feature's whole saved state (battle pass, achievements): read as a private copy, changed, then written back whole.
class SavedRecord(SavedField):
    # A fully separate copy, so nothing changes until replace().
    # Made through JSON, the save's format, so it looks as it would after a reload.
    def deep_copy(self, account_id: str) -> dict:
        with account_store.LOCK:
            return json.loads(json.dumps(self._value(account_id) or {}))

    # Stores `value` as the account's whole entry and marks the account to be written to disk.
    def replace(self, account_id: str, value: dict) -> None:
        account_id = str(account_id)
        with account_store.LOCK:
            data = account_store.profiles_view()
            data.setdefault(account_id, {})[self.key] = value
            data._commit()
