# The state behind the login limits: the lock after wrong passwords, and how many accounts each address made.
# Time is given in by the caller, so a test needs no clock.

import json
import os
import threading
from typing import Dict, List, Optional

from features.login import data


# Counts wrong passwords per key (an account name or an address) and locks a key that reaches the limit.
class LockoutTracker:
    # `max_failures` wrong passwords within `window` seconds lock the key for `window` seconds.
    def __init__(self, max_failures: int, window: float) -> None:
        self.max_failures = max_failures    # wrong passwords that lock a key
        self.window = window    # seconds the failures count together, and the length of a lock
        self._lock = threading.Lock()    # logins on several connections record at the same time
        self._failures: Dict[str, List[float]] = {}    # key -> [failures so far, when the first of them came]
        self._locked_until: Dict[str, float] = {}    # key -> when its lock ends

    # Seconds left of the lock on `key` at time `now`, 0 when it is not locked.
    def remaining(self, key: str, now: float) -> float:
        with self._lock:
            return max(0.0, self._locked_until.get(key, 0.0) - now)

    # Counts one wrong password of `key` at time `now`; the failure that reaches the limit starts the lock.
    def record_failure(self, key: str, now: float) -> None:
        with self._lock:
            self._forget_old(now)
            count, first = self._failures.get(key, [0, now])
            if now - first > self.window:
                count, first = 0, now
            count += 1
            if count >= self.max_failures:
                self._locked_until[key] = now + self.window
                self._failures.pop(key, None)
            else:
                self._failures[key] = [count, first]

    # Forgets the failures of `key`, after it logged in with the right password.
    def clear(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)

    # Drops the records that no longer count once there are too many; the caller holds the lock.
    def _forget_old(self, now: float) -> None:
        if len(self._failures) + len(self._locked_until) <= data.MAX_TRACKED_KEYS:
            return
        self._failures = {k: v for k, v in self._failures.items() if now - v[1] <= self.window}
        self._locked_until = {k: v for k, v in self._locked_until.items() if v > now}


# Remembers, in a file, the accounts each address created, so an address can be given a lifetime limit.
class AddressAccounts:
    # `path` is the file; `limit` the most accounts one address may create.
    def __init__(self, path: str, limit: int) -> None:
        self.limit = limit    # accounts one address may create
        self._path = path    # where the record is kept
        self._lock = threading.Lock()    # logins on several connections create accounts at the same time
        self._made: Optional[Dict[str, List[str]]] = None    # address key -> account names it created; read from the file on first use

    # The record, read from the file the first time; a file that is not there yet is an empty record.
    def _records(self) -> Dict[str, List[str]]:
        if self._made is None:
            try:
                with open(self._path, encoding="utf-8") as handle:
                    self._made = json.load(handle)
            except FileNotFoundError:
                self._made = {}
        return self._made

    # Whether the address `key` may still create an account.
    def has_room(self, key: str) -> bool:
        with self._lock:
            return len(self._records().get(key, [])) < self.limit

    # Notes that the address `key` created `account_id` and saves the record (a new account is rare, so the file is written at once).
    def record(self, key: str, account_id: str) -> None:
        with self._lock:
            records = self._records()
            records.setdefault(key, []).append(account_id)
            temporary = self._path + ".tmp"
            with open(temporary, "w", encoding="utf-8") as handle:
                json.dump(records, handle)
            os.replace(temporary, self._path)


# The tracker for accounts and for addresses, one each, used by every login.
LOCKS = LockoutTracker(data.MAX_FAILED_LOGINS, data.LOCKOUT_SECONDS)

# The record of accounts per address, made on first use because its folder is the account store's.
_ADDRESS_ACCOUNTS: Optional[AddressAccounts] = None


# The record of accounts per address, kept in `folder` (the account store's gate folder).
def address_accounts(folder: str) -> AddressAccounts:
    global _ADDRESS_ACCOUNTS
    if _ADDRESS_ACCOUNTS is None:
        _ADDRESS_ACCOUNTS = AddressAccounts(os.path.join(folder, data.ADDRESS_ACCOUNTS_FILE), data.ACCOUNTS_PER_ADDRESS)
    return _ADDRESS_ACCOUNTS

