# The run log files of each account, which let a chapter run be resumed or replayed.

from typing import Any, Callable, NamedTuple, Optional
import json
import os
import threading
import time

import account_store


# The folder of the run logs, gate/run_audit, which is the folder above this package so that saved logs stay where they were.
_RUN_AUDIT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run_audit")
# Keeps two threads from writing the same account's run log at once.
_audit_lock = threading.Lock()


# The folder of an account's run logs.
# It is named by the account's stored uuid, or by the account id when the account has none.
def _run_audit_acct_dir(account_id: str) -> str:
    u = account_store.get_store().uuid_of(account_id)
    return os.path.join(_RUN_AUDIT_DIR, str(u if u is not None else account_id))


# The file of the run log of `scope` (ch1, ch2, ch3 and so on) in the account's folder.
def _run_audit_path(account_id: str, scope: str) -> str:
    return os.path.join(_run_audit_acct_dir(account_id), "%s.jsonl" % str(scope))


# Deletes the run log of `scope`.
# A file that is missing or cannot be deleted is ignored, since the caller only wants the log gone.
def _remove_run_audit_file(account_id: str, scope: str) -> None:
    try:
        os.remove(_run_audit_path(account_id, scope))
    except FileNotFoundError:
        pass
    except OSError:
        pass


# Deletes all run logs of an account together with their folder.
# A folder that is missing or cannot be deleted is ignored, since the caller only wants the logs gone.
def _remove_run_audit_tree(account_id: str) -> None:
    import shutil
    try:
        shutil.rmtree(_run_audit_acct_dir(account_id))
    except FileNotFoundError:
        pass
    except OSError:
        pass


# Adds one row to the run log of `scope`: the time, the row kind `kind` and the floor, room, node and payload that are given.
# The row is flushed to disk at once, so a crash cannot lose a row that was reported as written.
# A payload that cannot be turned into JSON, or a write that fails, drops the row without an error.
def append_run_audit(account_id: str, kind: str, floor_id: Optional[int] = None, room_num: Optional[int] = None, payload: Optional[dict] = None,
                     scope: str = "ch1", node_id: Optional[int] = None) -> None:
    account_id = str(account_id)
    evt = {"t": round(time.time(), 3), "k": str(kind)}
    if node_id is not None:
        evt["n"] = node_id
    if floor_id is not None:
        evt["f"] = floor_id
    if room_num is not None:
        evt["r"] = room_num
    if payload:
        evt["p"] = payload
    try:
        line = json.dumps(evt, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        return
    with _audit_lock:
        try:
            os.makedirs(_run_audit_acct_dir(account_id), exist_ok=True)
            with open(_run_audit_path(account_id, scope), "a", encoding="utf-8") as f:
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            pass


# The rows of the run log of `scope`, oldest first, or an empty list when there is no log.
# It stops at the first row that cannot be read, so a half-written last line does not break a resume.
def read_run_audit(account_id: str, scope: str = "ch1") -> list:
    account_id = str(account_id)
    with _audit_lock:
        try:
            with open(_run_audit_path(account_id, scope), "r", encoding="utf-8") as f:
                raw = f.read()
        except FileNotFoundError:
            return []
        except OSError:
            return []
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except (ValueError, TypeError):
            break
    return out


# Replaces the run log of `scope` by the rows in `events`.
# It writes a temporary file first and swaps it in, so the log is never left half written.
# A row that cannot be turned into JSON is skipped.
def rewrite_run_audit(account_id: str, scope: str, events: list) -> None:
    account_id = str(account_id)
    lines = []
    for e in events:
        try:
            lines.append(json.dumps(e, separators=(",", ":"), ensure_ascii=False))
        except (TypeError, ValueError):
            continue
    body = ("\n".join(lines) + "\n") if lines else ""
    with _audit_lock:
        try:
            os.makedirs(_run_audit_acct_dir(account_id), exist_ok=True)
            path = _run_audit_path(account_id, scope)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except OSError:
            pass


# One logged row as the shortening reads it: its kind, node, floor, room and payload (never None).
class _Row(NamedTuple):
    kind: str                  # the row kind: "room_cleared", "scene_var" and so on
    node: Optional[int]        # the chapter node it belongs to
    floor: Optional[int]       # the floor, or None for a row that belongs to no room
    room: Optional[int]        # the room, or None
    payload: dict              # what the row records


# What one kept row writes out: the row kind, floor, room and payload.
_Given = tuple[str, Optional[int], Optional[int], Optional[dict]]


# One thing the log records, of which only the newest row is kept.
class _Kept(NamedTuple):
    take: Callable[[_Row], Optional[tuple]]    # gives (key, data) of a row that is of this kind, else None; a newer row of the key wins
    give: Callable[[tuple, Any], _Given]       # (key, data) -> the row to write
    order: Callable[[tuple], Any] = lambda key: key    # sorts the kept rows; the game replays them in this order


# Whether the row belongs to a room.
def _in_room(row: _Row) -> bool:
    return row.floor is not None and row.room is not None


# Makes the `take` of a row kind that belongs to a room: its key is (floor, room, *parts(row)).
# `parts` gives the rest of the key, or None when the row lacks what identifies it; `data` gives what is kept besides the node.
def _take_in_room(kind: str, parts: Callable[[_Row], Optional[tuple]],
                  data: Callable[[_Row], Any] = lambda row: None) -> Callable[[_Row], Optional[tuple]]:
    # The key and data of one row.
    def take(row: _Row) -> Optional[tuple]:
        if row.kind != kind or not _in_room(row):
            return None
        rest = parts(row)
        return None if rest is None else ((row.floor, row.room, *rest), data(row))
    return take


# Makes the `give` of a row kind that belongs to a room: the room comes from the key, the payload from `payload(key, data)`.
def _give_in_room(kind: str, payload: Callable[[tuple, Any], Optional[dict]] = lambda key, data: None) -> Callable[[tuple, Any], _Given]:
    return lambda key, data: (kind, key[0], key[1], payload(key, data))


# The part of a key that names a payload field, or None when the field is empty: what identifies rows such as an area.
def _field(name: str) -> Callable[[_Row], Optional[tuple]]:
    return lambda row: (row.payload[name],) if row.payload.get(name) else None


# The take of the "scene_var" rows of one `var_kind`, keyed by name: "tower", "forever", or None for the rest.
# `in_room` says whether such a variable belongs to a room; the others of its kind are skipped.
def _take_var(var_kind: Optional[str], in_room: bool) -> Callable[[_Row], Optional[tuple]]:
    # The key and data of one scene variable row.
    def take(row: _Row) -> Optional[tuple]:
        name, kind = row.payload.get("name"), row.payload.get("kind")
        listed = kind == var_kind if var_kind is not None else kind not in ("tower", "forever")
        if row.kind != "scene_var" or not name or not listed or (in_room and not _in_room(row)):
            return None
        return ((row.floor, row.room, name) if in_room else name), row.payload.get("value")
    return take


# The story record row: keyed by the room it was read in.
def _take_story(row: _Row) -> Optional[tuple]:
    if row.kind != "story_record" or row.payload.get("room_id") is None:
        return None
    return row.payload["room_id"], row.payload.get("story_id")


# The route status row: keyed by the two rooms it joins, smaller first, as it is the same route either way.
def _take_route(row: _Row) -> Optional[tuple]:
    payload = row.payload
    if row.kind != "route_status" or payload.get("a") is None or payload.get("b") is None:
        return None
    return tuple(sorted((int(payload["a"]), int(payload["b"])))), bool(payload.get("open"))


# The task row: there is one task at a time, so its key is empty.
def _take_task(row: _Row) -> Optional[tuple]:
    if row.kind != "task" or row.payload.get("to") is None:
        return None
    return (), (row.payload["to"], row.payload.get("desc"))


# A key sorted by its floor, room and the text of its third part, as the third part can be of mixed types.
def _by_text(key: tuple) -> tuple:
    return key[0], key[1], str(key[2])


# What the log keeps, in the order the shortened log writes it.
# Each is the newest row of its key, as the older ones are undone by it.
_KEPT_ROWS = (
    _Kept(_take_in_room("room_cleared", lambda row: ()), _give_in_room("room_cleared")),
    _Kept(_take_var("tower", False), lambda key, data: ("scene_var", None, None, {"name": key, "value": data, "kind": "tower"})),
    _Kept(_take_var(None, True),
          _give_in_room("scene_var", lambda key, data: {"name": key[2], "value": data, "kind": "custom"})),
    _Kept(_take_var("forever", True),
          _give_in_room("scene_var", lambda key, data: {"name": key[2], "value": True, "kind": "forever"})),
    _Kept(_take_in_room("area_removed", lambda row: (row.payload["key"], row.payload.get("tag")) if row.payload.get("key") else None),
          _give_in_room("area_removed", lambda key, data: {"key": key[2], "tag": key[3]}), _by_text),
    _Kept(_take_in_room("scene_obj", _field("path"), lambda row: bool(row.payload.get("visible"))),
          _give_in_room("scene_obj", lambda key, data: {"path": key[2], "visible": data})),
    _Kept(_take_story, lambda key, data: ("story_record", None, None, {"room_id": key, "story_id": data})),
    _Kept(_take_route, lambda key, data: ("route_status", None, None, {"a": key[0], "b": key[1], "open": data})),
    _Kept(_take_in_room("npc_spawn", lambda row: None if row.payload.get("npc_id") is None else (int(row.payload["npc_id"]),),
                        lambda row: row.payload),
          _give_in_room("npc_spawn", lambda key, data: {name: data.get(name) for name in ("npc_id", "pos_key", "rotation", "name", "kind")})),
    _Kept(_take_in_room("npc_interact", lambda row: None if row.payload.get("npc_id") is None else (int(row.payload["npc_id"]),)),
          _give_in_room("npc_interact", lambda key, data: {"npc_id": key[2]})),
    _Kept(_take_in_room("obstacle", lambda row: (row.payload.get("key") or row.payload.get("tag"),)
                        if row.payload.get("key") or row.payload.get("tag") else None, lambda row: row.payload),
          _give_in_room("obstacle", lambda key, data: {"key": data.get("key"), "tag": data.get("tag"), "active": bool(data.get("active"))}),
          _by_text),
    _Kept(_take_in_room("plat", _field("name"), lambda row: row.payload),
          _give_in_room("plat", lambda key, data: {"name": data.get("name"), "anim": data.get("anim"), "is_move": bool(data.get("is_move"))})),
    _Kept(_take_in_room("effect_status", _field("effect_name")),
          _give_in_room("effect_status", lambda key, data: {"effect_name": key[2]})),
    _Kept(_take_in_room("server_save_npc", _field("name"), lambda row: row.payload.get("data")),
          _give_in_room("server_save_npc", lambda key, data: {"name": key[2], "data": data})),
    _Kept(_take_in_room("reversible_timeline", _field("path"), lambda row: row.payload),
          _give_in_room("reversible_timeline", lambda key, data: {"path": data.get("path"), "plat": data.get("plat"), "rewind": data.get("rewind")})),
    _Kept(_take_in_room("appoint_tp", lambda row: None if row.payload.get("dir") is None else (row.payload["dir"],),
                        lambda row: row.payload.get("pos_key")),
          _give_in_room("appoint_tp", lambda key, data: {"dir": key[2], "pos_key": data})),
    _Kept(_take_in_room("event", lambda row: None if row.payload.get("ev") is None else (row.payload["ev"], row.payload.get("ca"))),
          _give_in_room("event", lambda key, data: {"ev": key[2], "ca": key[3]}),
          lambda key: (key[0], key[1], key[2], key[3] if key[3] is not None else -1)),
    _Kept(_take_task, lambda key, data: ("task", None, None, {"to": data[0], "desc": data[1]})),
)


# One row of a run log: the current time, the row kind, the node, floor and room when set, and the payload when it is not empty.
def _log_row(kind: str, node: Optional[int], floor: Optional[int], room: Optional[int], payload: Optional[dict]) -> dict:
    row: dict = {"t": round(time.time(), 3), "k": kind}
    for name, value in (("n", node), ("f", floor), ("r", room)):
        if value is not None:
            row[name] = value
    if payload:
        row["p"] = payload
    return row


# The rows to keep of `events`: for each kind in `_KEPT_ROWS`, the newest row of every key, in that kind's order.
def _shortened(events: list) -> list:
    kept: list[dict] = [{} for _ in _KEPT_ROWS]
    for event in events:
        row = _Row(event.get("k"), event.get("n"), event.get("f"), event.get("r"), event.get("p") or {})
        for rows, what in zip(kept, _KEPT_ROWS):
            taken = what.take(row)
            if taken is not None:
                rows[taken[0]] = (taken[1], row.node)
                break
    shortened = []
    for rows, what in zip(kept, _KEPT_ROWS):
        for key, (data, node) in sorted(rows.items(), key=lambda item: what.order(item[0])):
            kind, floor, room, payload = what.give(key, data)
            shortened.append(_log_row(kind, node, floor, room, payload))
    return shortened


# Shortens the run log of `scope` to the newest row for each thing it records: a room cleared, a variable set, an area removed.
# Returns the number of rows before and after, or None when there was nothing to shorten or the log would not get shorter.
def compact_run_audit(account_id: str, scope: str) -> Optional[tuple]:
    try:
        events = read_run_audit(account_id, scope)
    except Exception:
        return None
    if len(events) < 2:
        return None
    shortened = _shortened(events)
    if len(shortened) >= len(events):
        return None
    rewrite_run_audit(account_id, scope, shortened)
    return (len(events), len(shortened))


# Whether the account has a run log file for `scope`.
def has_run_audit(account_id: str, scope: str = "ch1"):
    return os.path.exists(_run_audit_path(str(account_id), scope))


# Deletes the run log of `scope`, or all run logs of the account when `scope` is None.
# It holds the log lock, so it cannot cut across a write.
def clear_run_audit(account_id: str, scope: Optional[str] = None) -> None:
    with _audit_lock:
        if scope is None:
            _remove_run_audit_tree(str(account_id))
        else:
            _remove_run_audit_file(str(account_id), scope)
