# Per-account files with an in-memory working set and a background writer.

import atexit
import json
import os
import threading
import time
from typing import Optional

import gamedata

# The folder that holds the account files, next to this module.
BASE = os.path.dirname(os.path.abspath(__file__))
# The server number that is the high half of every account uuid; BEACON_SERVER_ID changes it, 3 by default.
SERVER_ID = int(os.environ.get("BEACON_SERVER_ID", "3"))
# The most accounts the store creates, 10000 by default (the server owner's choice of 2026-12-05, raised from 5000); BEACON_MAX_ACCOUNTS changes it.
MAX_ACCOUNTS = int(os.environ.get("BEACON_MAX_ACCOUNTS", "10000"))
# The most accounts that may be logged in at once, 30 by default; BEACON_MAX_ONLINE changes it.
MAX_ONLINE = int(os.environ.get("BEACON_MAX_ONLINE", "30"))
# Seconds between the writes of changed accounts, 1 by default, so a crash loses at most that second.
FLUSH_INTERVAL = float(os.environ.get("BEACON_FLUSH_INTERVAL", "1.0"))
# Seconds between the writes of the last logins and scores, which change often and matter little.
VOLATILE_INTERVAL = 30.0
# Seconds without use after which an unused account leaves memory, 5 minutes.
EVICT_IDLE = 300.0
# The longest a stop waits for the writer thread to finish its round, 10 seconds; a round takes well under one.
STOP_WAIT = 10.0
# Seconds after which a server lock that has not been refreshed no longer counts as held.
LOCK_STALE = 15.0
# The longest login name, 25 by default as the user decided; the game keeps at most 30 characters anyway.
NAME_MAX = int(os.environ.get("BEACON_NAME_MAX", "25"))
# Guards the store.
# Account changes happen in memory under it; files are only read under it when an account is first loaded or created.
# The writer turns an account into text under it and writes the file outside it.
LOCK = threading.RLock()


# The account is unknown, or its files are missing, unreadable or do not match the index.
class AccountMissing(KeyError):
    pass


# No more accounts may be created.
class AccountLimitReached(Exception):
    pass


# The account name has a bad length or contains control characters.
class InvalidAccountName(ValueError):
    pass


# Old single-file stores exist but have not been converted.
class StoreNotMigrated(RuntimeError):
    pass


# Another server process is using the account store.
class StoreLocked(RuntimeError):
    pass


# Writes `text` to `path` through a temporary file, so a crash leaves the old or the new file, never half of one.
# The rename is tried five times because Windows refuses it while another process reads the file.
# `fsync` also forces the data to disk.
def _write_atomic(path: str, text: str, fsync: bool = False) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        if fsync:
            f.flush()
            os.fsync(f.fileno())
    last = None
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except OSError as e:
            last = e
            time.sleep(0.02 * (attempt + 1))
    raise last


# The compact JSON text of `obj`, with its characters kept as they are.
def _dumps(obj: dict) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


# Whether `name` is a text of 1 to NAME_MAX characters without control characters.
def valid_name(name: str) -> bool:
    if not isinstance(name, str) or not 1 <= len(name) <= NAME_MAX:
        return False
    return not any(ord(c) < 32 or ord(c) == 127 for c in name)


# Whether the process `pid` still runs; a process that cannot be inspected counts as running.
def _pid_alive(pid) -> bool:
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    try:
        if os.name == "nt":
            import ctypes
            k = ctypes.windll.kernel32
            h = k.OpenProcess(0x1000, False, pid)
            if not h:
                return False
            code = ctypes.c_ulong()
            ok = k.GetExitCodeProcess(h, ctypes.byref(code))
            k.CloseHandle(h)
            return bool(ok) and code.value == 259
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except Exception:
        return False


# One loaded account: its saved records and how many sessions hold it.
class Account:
    __slots__ = ("uuid", "name", "profile", "warehouse", "netdisk", "dirty_p", "dirty_w", "refs", "last_access", "created")    # no per-object dict: thousands of accounts stay small in memory

    # Holds the saved records of one account and starts with no session, no changes and the time of use set to now.
    def __init__(self, uuid: int, name: str, profile: dict, warehouse: dict, netdisk: dict, created: int = 0) -> None:
        self.uuid, self.name, self.profile, self.warehouse, self.netdisk, self.created = uuid, name, profile, warehouse, netdisk, created    # the id, the name, the three saved records and the creation time
        self.dirty_p = self.dirty_w = False    # True while the profile (with the netdisk) or the warehouse waits to be written
        self.refs = 0    # how many sessions use the account, which keeps it in memory
        self.last_access = time.time()    # when the account was last used, for eviction

    # The id of the account's hero in a scene: 100000 plus the counter half of the uuid.
    def hero_entity_id(self) -> int:
        return 100000 + (self.uuid & 0xFFFFFFFF)


# Loads, creates, caches and writes accounts.
class AccountStore:
    # Opens the store in the folder `base`, BASE by default, and reads its index.
    # `max_accounts` and `server_id` default to the settings above, and `flusher` also starts the writer thread.
    def __init__(self, base=None, max_accounts=None, server_id=None, flusher: bool = False) -> None:
        self.base = os.path.abspath(base or BASE)    # the folder of all files of the store
        self.accounts_dir = os.path.join(self.base, "accounts")    # the folder of the indexes and the control files
        self.profiles_dir = os.path.join(self.base, "profiles")    # the folder of the profile files
        self.warehouses_dir = os.path.join(self.base, "warehouses")    # the folder of the warehouse files
        self.index_path = os.path.join(self.accounts_dir, "index.json")    # the index of accounts: name -> uuid and the fields that rarely change
        self.volatile_path = os.path.join(self.accounts_dir, "index_volatile.json")    # the index of the fields that change often: last login and scores
        self.lock_path = os.path.join(self.accounts_dir, ".server.lock")    # the file whose fresh time says that a server uses this store
        self.ctl_path = os.path.join(self.accounts_dir, ".ctl_flush")    # a file that tools create to ask the server to write everything now
        self.ack_path = os.path.join(self.accounts_dir, ".ctl_ack")    # the file the server writes once it has done that
        self.max_accounts = MAX_ACCOUNTS if max_accounts is None else max_accounts    # the most accounts this store creates
        self.server_id = SERVER_ID if server_id is None else server_id    # the high half of the uuids this store allocates
        self.loaded: dict = {}    # name -> account, for the accounts in memory
        self.index: dict = {"version": 1, "server_id": self.server_id, "next_counter": 1, "accounts": {}}    # the index of accounts, with the counter of the next uuid
        self.volatile: dict = {}    # name -> last login and scores
        self.by_uuid: dict = {}    # uuid -> name
        self._index_dirty = False    # True when the index changed and is not written yet
        self._vol_dirty = False    # True when the volatile index changed and is not written yet
        self._last_vol = time.time()    # when the volatile index was last written
        self._stop = threading.Event()    # set to stop the writer thread
        self._flush_lock = threading.RLock()    # held from marking accounts as saved until their files are written, so a stop waits for a write
        self._index_lock = threading.Lock()    # held while an index file is turned into text and written, so an older text never replaces a newer
        self._thread: Optional[threading.Thread] = None    # the writer thread, once started
        self._load_index()
        if flusher:
            self.start_flusher()

    # Whether the old single file stores exist in the folder.
    def _legacy_present(self) -> bool:
        return any(os.path.exists(os.path.join(self.base, f)) for f in ("profile_store.json", "warehouse_store.json"))

    # Reads the index of accounts, and makes an empty store when there is none.
    # It refuses an old store that was not converted, and a uuid that two accounts share.
    # The counter for the next uuid is kept above every uuid in use, and the volatile index is rebuilt when it does not match.
    def _load_index(self) -> None:
        with LOCK:
            if not os.path.exists(self.index_path):
                if self._legacy_present():
                    raise StoreNotMigrated("legacy stores found in %s but no accounts/index.json: run tools/migrate_account_store.py (server stopped) first" % self.base)
                for d in (self.accounts_dir, self.profiles_dir, self.warehouses_dir):
                    os.makedirs(d, exist_ok=True)
                _write_atomic(self.index_path, _dumps(self.index), fsync=True)
            for d in (self.profiles_dir, self.warehouses_dir):
                os.makedirs(d, exist_ok=True)
            self.index = gamedata.read_json(self.index_path)
            self.index.setdefault("accounts", {})
            self.by_uuid = {}
            for name, ent in self.index["accounts"].items():
                u = int(ent["uuid"])
                if u in self.by_uuid:
                    raise RuntimeError("duplicate uuid %d for %r and %r in the account index" % (u, self.by_uuid[u], name))
                self.by_uuid[u] = name
            highest = max((int(e["uuid"]) & 0xFFFFFFFF for e in self.index["accounts"].values()), default=0)
            self.index["next_counter"] = max(int(self.index.get("next_counter", 1)), highest + 1)
            self.server_id = int(self.index.get("server_id", self.server_id))
            if os.path.exists(self.volatile_path):
                try:
                    self.volatile = gamedata.read_json(self.volatile_path)
                except Exception:
                    self.volatile = {}
            if set(self.volatile) != set(self.index["accounts"]):
                self.rebuild_volatile()

    # Writes the index to disk and forces it out, since it is the only record of which accounts exist.
    # The changed mark is taken off before the text is made, so a change made meanwhile is written by the next round.
    def _persist_index(self) -> None:
        with self._index_lock:
            self._index_dirty = False
            try:
                _write_atomic(self.index_path, _dumps(self.index), fsync=True)
            except Exception:
                self._index_dirty = True
                raise

    # Writes the volatile index (last logins and scores) to disk.
    # The changed mark is taken off before the text is made, as for the index.
    def _persist_volatile(self) -> None:
        with self._index_lock:
            self._vol_dirty = False
            try:
                _write_atomic(self.volatile_path, _dumps(self.volatile))
            except Exception:
                self._vol_dirty = True
                raise
            self._last_vol = time.time()

    # Builds the volatile index again from the files of every account; an account that cannot be read gets an empty entry.
    def rebuild_volatile(self) -> None:
        vol = {}
        for name, ent in self.index["accounts"].items():
            try:
                acc = self._read_account(name, ent)
                vol[name] = self._volatile_of(acc.profile)
            except AccountMissing:
                vol[name] = {"last_login": 0, "scores": {"infinite": {}, "boss": {}}}
        self.volatile = vol
        self._vol_dirty = True

    # The fields of the index entry that rarely change: display name, lower case nickname for search and face.
    @staticmethod
    def _stable_of(name: str, profile: dict) -> dict:
        nick = str(profile.get("nickname") or name)
        return {"display_name": nick, "nickname_lc": nick.lower(), "face_id": int(profile.get("face_id") or 0)}

    # The fields of the volatile index: the last login and the two kinds of score.
    @staticmethod
    def _volatile_of(profile: dict) -> dict:
        return {"last_login": int(profile.get("last_login_time") or 0),
                "scores": {"infinite": profile.get("infinite_scores") or {}, "boss": profile.get("boss_fight_pass_times") or {}}}

    # The names of all accounts.
    def names(self) -> list:
        with LOCK:
            return list(self.index["accounts"])

    # How many accounts exist.
    def count(self) -> int:
        return len(self.index["accounts"])

    # Whether an account has the name `name`.
    def exists(self, name: str) -> bool:
        return str(name) in self.index["accounts"]

    # The uuid of the account `name`, or None.
    def uuid_of(self, name):
        ent = self.index["accounts"].get(str(name))
        return int(ent["uuid"]) if ent else None

    # The name of the account with the uuid `uuid`, or None.
    def name_of(self, uuid: int) -> Optional[str]:
        try:
            return self.by_uuid.get(int(uuid))
        except (TypeError, ValueError):
            return None

    # The index entry of the account `name`, with its volatile fields and its name added, or None.
    def summary(self, name):
        ent = self.index["accounts"].get(str(name))
        if not ent:
            return None
        d = dict(ent)
        d.update(self.volatile.get(str(name)) or {})
        d["name"] = str(name)
        return d

    # The file of the profile and netdisk of the account with the uuid `uuid`.
    def _profile_path(self, uuid: int) -> str:
        return os.path.join(self.profiles_dir, "account_%d.json" % uuid)

    # The file of the warehouse of the account with the uuid `uuid`.
    def _warehouse_path(self, uuid: int) -> str:
        return os.path.join(self.warehouses_dir, "warehouse_%d.json" % uuid)

    # Reads the account `name` with the index entry `ent` from its two files.
    # It raises AccountMissing when a file is missing or unreadable, belongs to another account or has no warehouse.
    def _read_account(self, name: str, ent: dict) -> Account:
        uuid = int(ent["uuid"])
        try:
            pf = gamedata.read_json(self._profile_path(uuid))
            wf = gamedata.read_json(self._warehouse_path(uuid))
        except (OSError, ValueError) as e:
            raise AccountMissing("%s: account files missing or unreadable (%s)" % (name, e))
        for meta in (pf.get("_meta") or {}, wf.get("_meta") or {}):
            if meta.get("account_id") != name or int(meta.get("uuid", -1)) != uuid:
                raise AccountMissing("%s: account file does not match the index (meta %r)" % (name, meta))
        wh = wf.get("warehouse")
        if not isinstance(wh, dict):
            raise AccountMissing("%s: warehouse file has no warehouse" % name)
        wh.setdefault("instances", {})
        wh.setdefault("next_instance_id", 1)
        wh.setdefault("equipped", {})
        return Account(uuid, name, pf.get("profile") or {}, wh, pf.get("netdisk") or {}, (pf.get("_meta") or {}).get("created", 0))

    # The loaded account `name`, loading it first; raises AccountMissing for an unknown one.
    def get(self, name) -> Account:
        name = str(name)
        with LOCK:
            acc = self.loaded.get(name)
            if acc is not None:
                acc.last_access = time.time()
                return acc
            ent = self.index["accounts"].get(name)
            if ent is None:
                raise AccountMissing(name)
            acc = self._read_account(name, ent)
            self.loaded[name] = acc
            return acc

    # The account `name`, or None when it does not exist or cannot be read.
    def try_get(self, name):
        try:
            return self.get(name)
        except AccountMissing:
            return None

    # The account `name`, with one more session counted as using it, so it is not evicted.
    def acquire(self, name: str) -> Account:
        with LOCK:
            acc = self.get(name)
            acc.refs += 1
            return acc

    # Counts one session less for the account `name`, and writes the accounts that changed.
    def release(self, name: str) -> None:
        with LOCK:
            acc = self.loaded.get(str(name))
            if acc is not None:
                acc.refs = max(0, acc.refs - 1)
        self.flush_dirty()

    # Creates the account `name` with empty records and gives it; `force` ignores the limit on accounts.
    # It raises InvalidAccountName, FileExistsError or AccountLimitReached.
    # The files and the index are written at once, since the account must exist after a crash.
    def create(self, name: str, force: bool = False) -> Account:
        name = str(name)
        if not valid_name(name):
            raise InvalidAccountName(name)
        with LOCK:
            if name in self.index["accounts"]:
                raise FileExistsError(name)
            if not force and len(self.index["accounts"]) >= self.max_accounts:
                raise AccountLimitReached(name)
            uuid = (int(self.server_id) << 32) | int(self.index["next_counter"])
            now = int(time.time())
            meta = {"schema": 1, "account_id": name, "uuid": uuid, "created": now}
            _write_atomic(self._profile_path(uuid), _dumps({"_meta": meta, "profile": {}, "netdisk": {}}), fsync=True)
            _write_atomic(self._warehouse_path(uuid), _dumps({"_meta": meta, "warehouse": {"instances": {}, "next_instance_id": 1, "equipped": {}}}), fsync=True)
            ent = {"uuid": uuid, "created": now, "hidden": name.startswith("__")}
            ent.update(self._stable_of(name, {}))
            self.index["accounts"][name] = ent
            self.by_uuid[uuid] = name
            self.index["next_counter"] = int(self.index["next_counter"]) + 1
            self.volatile[name] = self._volatile_of({})
            self._persist_index()
            self._vol_dirty = True
            acc = Account(uuid, name, {}, {"instances": {}, "next_instance_id": 1, "equipped": {}}, {}, now)
            self.loaded[name] = acc
            return acc

    # Removes the account `name` and its files; gives its uuid, or None when it does not exist.
    def delete(self, name):
        name = str(name)
        with LOCK:
            ent = self.index["accounts"].get(name)
            if ent is None:
                return None
            uuid = int(ent["uuid"])
            self.loaded.pop(name, None)
            del self.index["accounts"][name]
            self.by_uuid.pop(uuid, None)
            self.volatile.pop(name, None)
            self._persist_index()
            self._persist_volatile()
        for path in (self._profile_path(uuid), self._warehouse_path(uuid)):
            try:
                os.remove(path)
            except OSError:
                pass
        return uuid

    # Notes that the "profile" or the "warehouse" of the loaded account `name` changed, so the writer saves it.
    def mark(self, name: str, kind: str) -> None:
        with LOCK:
            acc = self.loaded.get(str(name))
            if acc is None:
                return
            if kind == "profile":
                acc.dirty_p = True
            elif kind == "warehouse":
                acc.dirty_w = True

    # Marks the same kind of change for every account in `names`.
    def mark_many(self, names: set, kind: str) -> None:
        for n in names:
            self.mark(n, kind)

    # The texts to write for the changed accounts, as (account, profile text, warehouse text), and clears their changed marks.
    # `only` limits it to some names. An account that changes while it is turned into text is left for the next round.
    # The index and the volatile index are updated here when the profile changed what they hold.
    def _snapshot_dirty(self, only: Optional[set] = None) -> list:
        out = []
        with LOCK:
            for name, acc in list(self.loaded.items()):
                if only is not None and name not in only:
                    continue
                if not (acc.dirty_p or acc.dirty_w):
                    continue
                try:
                    meta = {"schema": 1, "account_id": name, "uuid": acc.uuid, "created": acc.created}
                    p = _dumps({"_meta": meta, "profile": acc.profile, "netdisk": acc.netdisk}) if acc.dirty_p else None
                    w = _dumps({"_meta": meta, "warehouse": acc.warehouse}) if acc.dirty_w else None
                except RuntimeError:
                    continue
                out.append((acc, p, w))
                if p is not None:
                    acc.dirty_p = False
                if w is not None:
                    acc.dirty_w = False
                ent = self.index["accounts"].get(name)
                if p is not None and ent is not None:
                    st = self._stable_of(name, acc.profile)
                    if any(ent.get(k) != v for k, v in st.items()):
                        ent.update(st)
                        self._index_dirty = True
                    vol = self._volatile_of(acc.profile)
                    if self.volatile.get(name) != vol:
                        self.volatile[name] = vol
                        self._vol_dirty = True
        return out

    # Writes the texts of `snaps`; an account whose file fails is marked changed again; gives how many failed.
    def _write_snapshots(self, snaps: list) -> int:
        failed = 0
        for acc, p, w in snaps:
            try:
                if p is not None:
                    _write_atomic(self._profile_path(acc.uuid), p)
                if w is not None:
                    _write_atomic(self._warehouse_path(acc.uuid), w)
            except OSError:
                failed += 1
                with LOCK:
                    acc.dirty_p = acc.dirty_p or p is not None
                    acc.dirty_w = acc.dirty_w or w is not None
        return failed

    # Writes the changed accounts (only `only` when given) and the index; gives how many accounts were written.
    # It holds the flush lock the whole time, so that a stop cannot pass a write that is half done.
    def flush_dirty(self, only: Optional[set] = None) -> int:
        with self._flush_lock:
            snaps = self._snapshot_dirty(only)
            failed = self._write_snapshots(snaps)
            with LOCK:
                idx_dirty = self._index_dirty
            if idx_dirty:
                self._persist_index()
            return len(snaps) - failed

    # Writes the changed accounts of `names` at once, or of all accounts, with the volatile index, when none are named.
    def flush_now(self, *names) -> None:
        self.flush_dirty(only=set(str(n) for n in names) if names else None)
        if not names:
            self.flush_volatile()

    # Writes the volatile index when it changed.
    def flush_volatile(self) -> None:
        with self._flush_lock:
            if self._vol_dirty:
                self._persist_volatile()

    # Writes everything that changed.
    def flush_all(self) -> None:
        self.flush_dirty()
        self.flush_volatile()

    # Drops from memory the accounts that no session uses, that have no changes and that were idle for EVICT_IDLE seconds.
    def evict_idle(self) -> None:
        now = time.time()
        with LOCK:
            for name, acc in list(self.loaded.items()):
                if acc.refs == 0 and not (acc.dirty_p or acc.dirty_w) and now - acc.last_access > EVICT_IDLE:
                    del self.loaded[name]

    # Refreshes the lock file that tells other processes that this server uses the store.
    def _heartbeat_lock(self) -> None:
        try:
            _write_atomic(self.lock_path, _dumps({"pid": os.getpid(), "t": time.time()}))
        except OSError:
            pass

    # Whether a running server holds the lock file of the folder `base`, and what the file says.
    @staticmethod
    def lock_is_fresh(base: Optional[str] = None) -> tuple:
        path = os.path.join(os.path.abspath(base or BASE), "accounts", ".server.lock")
        try:
            d = gamedata.read_json(path)
            return (time.time() - float(d.get("t", 0)) < LOCK_STALE) and _pid_alive(int(d.get("pid", 0))), d
        except Exception:
            return False, {}

    # Takes the store lock and starts the writer thread; it refuses when another server holds the lock.
    def start_flusher(self) -> None:
        fresh, d = self.lock_is_fresh(self.base)
        if fresh and d.get("pid") != os.getpid():
            raise StoreLocked("another server (pid %s) holds %s" % (d.get("pid"), self.lock_path))
        self._heartbeat_lock()
        self._stop.clear()
        self._thread = threading.Thread(target=self._flusher, name="account-flusher", daemon=True)
        self._thread.start()
        atexit.register(self.shutdown)

    # The loop of the writer thread.
    # It writes the changed accounts once a FLUSH_INTERVAL and the volatile index once a VOLATILE_INTERVAL.
    # It also drops idle accounts, refreshes the lock, and writes everything at once when a flush request file appears.
    def _flusher(self) -> None:
        last = 0.0
        while not self._stop.wait(0.25):
            try:
                if os.path.exists(self.ctl_path):
                    self.flush_all()
                    try:
                        os.remove(self.ctl_path)
                    except OSError:
                        pass
                    _write_atomic(self.ack_path, _dumps({"t": time.time()}))
                now = time.time()
                if now - last >= FLUSH_INTERVAL:
                    last = now
                    self.flush_dirty()
                    if self._vol_dirty and now - self._last_vol >= VOLATILE_INTERVAL:
                        self.flush_volatile()
                    self.evict_idle()
                    self._heartbeat_lock()
            except Exception as e:
                print("[account_store] flusher error: %r" % (e,), flush=True)

    # Stops the writer, waits for any write in progress, writes everything that changed and removes the lock file.
    # Without the wait a change that another thread had marked as saved but not yet written was lost when the process ended.
    def shutdown(self) -> None:
        self._stop.set()
        try:
            thread = self._thread
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=STOP_WAIT)
            with self._flush_lock:
                self.flush_all()
        finally:
            try:
                if os.path.exists(self.lock_path):
                    os.remove(self.lock_path)
            except OSError:
                pass


# Presents the loaded accounts as one dictionary keyed by account name.
class _View:
    # Presents the accounts of `store` by their `kind` of record: "profile", "warehouse" or "netdisk".
    def __init__(self, store: AccountStore, kind: str) -> None:
        self._store, self._kind = store, kind    # the store and the kind of record, "profile", "warehouse" or "netdisk"
        self.touched: set = set()    # the names of the accounts used through this view

    # The record of this kind in the account `acc`.
    def _dict(self, acc: Account) -> dict:
        return acc.profile if self._kind == "profile" else (acc.warehouse if self._kind == "warehouse" else acc.netdisk)

    # The record of the account `name` (counted as touched), or `default` when it does not exist.
    def get(self, name, default=None) -> dict:
        acc = self._store.try_get(name)
        if acc is None:
            return default
        self.touched.add(acc.name)
        return self._dict(acc)

    # The record of the account `name`, counted as touched.
    def __getitem__(self, name):
        acc = self._store.get(name)
        self.touched.add(acc.name)
        return self._dict(acc)

    # Replaces the content of the record of the account `name` by `value`, in place so other holders see it.
    def __setitem__(self, name, value) -> None:
        acc = self._store.get(name)
        self.touched.add(acc.name)
        d = self._dict(acc)
        if value is not d:
            d.clear()
            d.update(value)

    # Whether an account has the name `name`.
    def __contains__(self, name):
        return self._store.exists(name)

    # The record of the account `name`, with the keys of `default` added where it lacks them.
    def setdefault(self, name: str, default: Optional[dict] = None) -> dict:
        acc = self._store.get(name)
        self.touched.add(acc.name)
        d = self._dict(acc)
        if isinstance(default, dict):
            for k, v in default.items():
                d.setdefault(k, v)
        return d

    # Marks the touched accounts as changed, so the writer saves them; a netdisk change is saved with the profile.
    def _commit(self) -> None:
        self._store.mark_many(self.touched, "warehouse" if self._kind == "warehouse" else "profile")


# The one store of the server, made on first use.
_STORE = None


# The one store, made on first use.
def get_store() -> AccountStore:
    global _STORE
    if _STORE is None:
        with LOCK:
            if _STORE is None:
                _STORE = AccountStore()
    return _STORE


# Replaces the one store by a new one in the folder `base`, after shutting down the old one; `kw` goes to AccountStore.
def configure(base=None, **kw):
    global _STORE
    with LOCK:
        if _STORE is not None:
            try:
                _STORE.shutdown()
            except Exception:
                pass
        _STORE = AccountStore(base=base, **kw)
        return _STORE


# The profiles of all accounts as one dictionary keyed by name.
def profiles_view() -> _View:
    return _View(get_store(), "profile")


# The warehouses of all accounts as one dictionary keyed by name.
def warehouses_view() -> _View:
    return _View(get_store(), "warehouse")


# The netdisks of all accounts as one dictionary keyed by name.
def netdisk_view() -> _View:
    return _View(get_store(), "netdisk")
