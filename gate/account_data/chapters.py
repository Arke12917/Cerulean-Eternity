# The story progress of an account: finished nodes, cleared rooms, scene variables, active runs and resets.

from typing import Optional
from saved_fields import SavedDict, SavedIds
from account_data.base import _load_profiles, _lock, _save_profiles, load_profile
from account_data.run_audit import clear_run_audit


# The floor number that starts a saved room key such as "102301:5", or None when the key has no number in front.
# The keys of cleared rooms, removed areas and scene variables all begin with their floor, so a floor reset finds them by it.
def _lead_int(key) -> Optional[int]:
    try:
        return int(str(key).split(":", 1)[0])
    except (ValueError, IndexError):
        return None


# Counts one more finished guide for the account and remembers `guide_id` as the last one.
# The id is also added to the finished guide ids, unless it is None.
# Returns the new count.
def bump_guide_completed(account_id: str, guide_id: Optional[int]) -> int:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        acct["guide_complete_counter"] = acct.get("guide_complete_counter", 0) + 1
        acct["last_guide_completed_id"] = guide_id
        if guide_id is not None:
            finished = set(acct.get("finished_guide_ids") or [])
            finished.add(guide_id)
            acct["finished_guide_ids"] = sorted(finished)
        _save_profiles(data)
        return acct["guide_complete_counter"]


# How many guides the account has finished.
def get_guide_completed_counter(account_id: str):
    profile = load_profile(account_id)
    return profile.get("guide_complete_counter", 0)


# The ids of the guides the account finished, as a new list.
get_finished_guide_ids = SavedIds("finished_guide_ids").listed


# Records that the story node `node_id` is finished.
# Returns whether it was new, so the caller can give its rewards only once.
def mark_node_finished(account_id: str, node_id: int) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        finished = set(acct.get("finished_node_ids") or [])
        is_new = node_id not in finished
        finished.add(node_id)
        acct["finished_node_ids"] = sorted(finished)
        _save_profiles(data)
        return is_new


# Takes the story node `node_id` out of the finished nodes.
# Nothing is saved when it was not there.
def unmark_node_finished(account_id: str, node_id) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        finished = set(acct.get("finished_node_ids") or [])
        if node_id in finished:
            finished.discard(node_id)
            acct["finished_node_ids"] = sorted(finished)
            data[account_id] = acct
            _save_profiles(data)


# The ids of the story nodes the account finished, as a new list.
get_finished_node_ids = SavedIds("finished_node_ids").listed


# Saves a settlement that was not completed yet in `scope`: the node `node_id` and a label `tag`.
# It replaces the earlier one of that scope.
def set_pending_settle(account_id: str, scope: str, node_id, tag) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        acct.setdefault("pending_settle", {})[scope] = {
            "node_id": node_id, "tag": tag,
        }
        _save_profiles(data)


# The settlement still waiting in `scope`, or None when there is none.
def get_pending_settle(account_id: str, scope: str):
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        return (acct.get("pending_settle") or {}).get(scope)


# Drops the settlement waiting in `scope`; nothing is saved when there was none.
def clear_pending_settle(account_id: str, scope: str) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        ps = acct.get("pending_settle")
        if ps and scope in ps:
            del ps[scope]
            _save_profiles(data)


# Records that the hub journey event `event_id` is finished.
def mark_journey_event_finished(account_id: str, event_id: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        finished = set(acct.get("finished_journey_event_ids") or [])
        finished.add(int(event_id))
        acct["finished_journey_event_ids"] = sorted(finished)
        _save_profiles(data)


# Takes the hub journey event `event_id` out of the finished events.
# Nothing is saved when it was not there.
def unmark_journey_event_finished(account_id: str, event_id: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        finished = set(acct.get("finished_journey_event_ids") or [])
        if int(event_id) in finished:
            finished.discard(int(event_id))
            acct["finished_journey_event_ids"] = sorted(finished)
            data[account_id] = acct
            _save_profiles(data)


# The ids of the hub journey events the account finished, as a new list.
get_finished_journey_event_ids = SavedIds("finished_journey_event_ids").listed


# Records that the tutorial group `group_id` is finished.
def mark_teaching_finished(account_id: str, group_id) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        finished = set(acct.get("finished_teaching_ids") or [])
        finished.add(group_id)
        acct["finished_teaching_ids"] = sorted(finished)
        _save_profiles(data)


# The ids of the tutorial groups the account finished, as a new list.
get_finished_teaching_ids = SavedIds("finished_teaching_ids").listed


# Records that the treasure box `box_id` was opened.
def mark_box_opened(account_id: str, box_id: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        opened = set(acct.get("opened_box_ids") or [])
        opened.add(box_id)
        acct["opened_box_ids"] = sorted(opened)
        _save_profiles(data)


# Marks the boxes in `box_ids`, one id or a list, as not opened.
# Nothing is saved when none of them was opened.
def unmark_box_opened(account_id: str, box_ids) -> None:
    if isinstance(box_ids, int):
        box_ids = [box_ids]
    box_ids = set(box_ids)
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        opened = set(acct.get("opened_box_ids") or [])
        if opened & box_ids:
            acct["opened_box_ids"] = sorted(opened - box_ids)
            data[account_id] = acct
            _save_profiles(data)


# The ids of the treasure boxes the account opened, as a new list.
get_opened_box_ids = SavedIds("opened_box_ids").listed


# Records that the treasure box `box_id` was unlocked.
def mark_box_unlocked(account_id: str, box_id) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        s = set(acct.get("unlocked_box_ids") or [])
        s.add(int(box_id))
        acct["unlocked_box_ids"] = sorted(s)
        _save_profiles(data)


# Marks the boxes in `box_ids`, one id or a list, as not unlocked.
# Nothing is saved when none of them was unlocked.
def unmark_box_unlocked(account_id: str, box_ids) -> None:
    if isinstance(box_ids, int):
        box_ids = [box_ids]
    box_ids = {int(b) for b in box_ids}
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        s = set(acct.get("unlocked_box_ids") or [])
        if s & box_ids:
            acct["unlocked_box_ids"] = sorted(s - box_ids)
            data[account_id] = acct
            _save_profiles(data)


# The ids of the treasure boxes the account unlocked, as a new list.
get_unlocked_box_ids = SavedIds("unlocked_box_ids").listed


# Records that the room `room_num` of the floor `floor_id` is cleared, saved under the key "floor:room".
def mark_room_cleared(account_id: str, floor_id: int, room_num: int) -> None:
    account_id = str(account_id)
    key = f"{floor_id}:{room_num}"
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        cleared = set(acct.get("cleared_room_keys") or [])
        cleared.add(key)
        acct["cleared_room_keys"] = sorted(cleared)
        _save_profiles(data)


# Removes the rooms in `keys`, each a (floor, room) pair, from the cleared rooms.
# Nothing is saved when none of them was cleared.
def unmark_rooms_cleared(account_id: str, keys) -> None:
    account_id = str(account_id)
    want = {f"{f}:{r}" for (f, r) in keys}
    if not want:
        return
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id)
        if not acct:
            return
        cur = set(acct.get("cleared_room_keys") or [])
        new = cur - want
        if new != cur:
            acct["cleared_room_keys"] = sorted(new)
            _save_profiles(data)


# The cleared rooms, as a set of (floor, room) pairs.
# A saved key that is not in the form "floor:room" is skipped.
def get_cleared_room_keys(account_id: str) -> set:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        keys = list(acct.get("cleared_room_keys") or [])
    result = set()
    for key in keys:
        try:
            floor_str, room_str = key.split(":", 1)
            result.add((int(floor_str), int(room_str)))
        except (ValueError, AttributeError):
            continue
    return result


# Records that the area `key` with the label `tag` was removed from the room `room_num` of the floor `floor_id`.
# The same area is not recorded twice.
def mark_area_removed(account_id: str, floor_id, room_num, key, tag) -> None:
    account_id = str(account_id)
    room_key = f"{floor_id}:{room_num}"
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        removed = acct.setdefault("removed_areas", {})
        room_list = removed.setdefault(room_key, [])
        entry = {"key": key, "tag": tag}
        if entry not in room_list:
            room_list.append(entry)
            _save_profiles(data)


# The areas removed from the room `room_num` of the floor `floor_id`, as a list of their key and tag.
def get_removed_areas(account_id: str, floor_id: int, room_num: int) -> list:
    account_id = str(account_id)
    room_key = f"{floor_id}:{room_num}"
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        removed = acct.get("removed_areas") or {}
        return list(removed.get(room_key) or [])


# Saves the scene variable `name` set to `value` in the room `room_num` of the floor `floor_id`.
# The kind "tower" is kept for the whole tower with its value, and the kind "forever" is kept for the room as a name only.
# Any other kind is kept for the room with its value, and nothing is written when the saved value is the same.
def persist_scene_var(account_id: str, floor_id: int, room_num: int, name: str, value: Optional[bool], kind: str) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        sv = acct.setdefault("scene_vars", {})
        changed = False
        if kind == "tower":
            tw = sv.setdefault("tower", {})
            if tw.get(name) != value:
                tw[name] = value
                changed = True
        else:
            room_key = f"{floor_id}:{room_num}"
            room = sv.setdefault(room_key, {})
            if kind == "forever":
                lst = room.setdefault("forever", [])
                if name not in lst:
                    lst.append(name)
                    changed = True
            else:
                cust = room.setdefault("custom", {})
                if cust.get(name) != value:
                    cust[name] = value
                    changed = True
        if changed:
            _save_profiles(data)


# Drops the tower-wide scene variable `name`; nothing is saved when it was not set.
def forget_tower_scene_var(account_id: str, name: str) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id)
        if not acct:
            return
        tw = (acct.get("scene_vars") or {}).get("tower")
        if isinstance(tw, dict) and name in tw:
            del tw[name]
            _save_profiles(data)


# Drops all scene variables of the rooms in `keys`, each a (floor, room) pair.
# Nothing is saved when none of them had any.
def forget_rooms_scene_vars(account_id: str, keys: set) -> None:
    account_id = str(account_id)
    want = {f"{f}:{r}" for (f, r) in keys}
    if not want:
        return
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id)
        if not acct:
            return
        sv = acct.get("scene_vars")
        if not isinstance(sv, dict):
            return
        removed = [k for k in list(sv) if k in want]
        for k in removed:
            del sv[k]
        if removed:
            _save_profiles(data)


# Drops all scene variables of the room `room_num` of the floor `floor_id`.
def forget_room_scene_vars(account_id: str, floor_id: int, room_num: int) -> None:
    account_id = str(account_id)
    room_key = f"{floor_id}:{room_num}"
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id)
        if not acct:
            return
        sv = acct.get("scene_vars")
        if sv and room_key in sv:
            del sv[room_key]
            _save_profiles(data)


# A copy of the saved scene variables: the tower-wide ones and those of each room.
get_persisted_scene_vars = SavedDict("scene_vars").shallow_copy


# Saves whether the scene object at `path` in the room `room_num` of the floor `floor_id` is visible.
# Nothing is written when the saved state is the same.
def persist_scene_obj(account_id: str, floor_id, room_num, path, visible) -> None:
    account_id = str(account_id)
    room_key = f"{floor_id}:{room_num}"
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        objs = acct.setdefault("scene_objs", {})
        room = objs.setdefault(room_key, {})
        if room.get(path) != bool(visible):
            room[path] = bool(visible)
            _save_profiles(data)


# A copy of the saved scene object states, by room.
get_persisted_scene_objs = SavedDict("scene_objs").shallow_copy


# Saves the run in progress: its challenge type, chapter, stage point and entry node.
# Nothing is written when the saved run is the same.
def set_active_run(account_id, challenge_type: int, chapter, point_id, entry_node) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        rec = {"challenge_type": challenge_type, "chapter": chapter,
               "point_id": point_id, "entry_node": entry_node}
        if acct.get("active_run") != rec:
            acct["active_run"] = rec
            _save_profiles(data)


# A copy of the run in progress, or None when there is none.
def get_active_run(account_id: str):
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        ar = acct.get("active_run")
        return dict(ar) if isinstance(ar, dict) else None


# The floors that have saved room state, as a set of floor numbers.
# They are found from the cleared rooms, removed areas, routes, scene variables and scene objects.
def get_run_scoped_floors(account_id: str):
    account_id = str(account_id)
    floors = set()

    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        for k in (acct.get("cleared_room_keys") or []):
            f = _lead_int(k)
            if f is not None:
                floors.add(f)
        for src in ("removed_areas", "route_status", "scene_vars", "scene_objs"):
            for k in (acct.get(src) or {}):
                if k == "tower":
                    continue
                f = _lead_int(k)
                if f is not None:
                    floors.add(f)
    return floors


# Records that the story `story_id` is the one saved for the room `room_id`.
# Nothing is written when the saved story is the same.
def mark_story_record(account_id: str, room_id: int, story_id: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        records = acct.setdefault("story_records", {})
        room_key = str(room_id)
        if records.get(room_key) != story_id:
            records[room_key] = story_id
            _save_profiles(data)


# The saved story of each room, as a list of the room id and the story id.
# A key that is not a number is skipped.
def get_story_records(account_id: str) -> list:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        records = acct.get("story_records") or {}
    result = []
    for room_key, story_id in records.items():
        try:
            result.append({"room_id": int(room_key), "story_id": story_id})
        except (ValueError, TypeError):
            continue
    return result


# Saves whether the route between the rooms `room_a` and `room_b` of the floor `floor_id` is open.
# The two rooms are put in order, so the same route is found whichever room is named first.
def set_route_status(account_id: str, floor_id: int, room_a: int, room_b: int, is_open: bool) -> None:
    account_id = str(account_id)
    lo, hi = sorted((int(room_a), int(room_b)))
    key = f"{floor_id}:{lo}-{hi}"
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        routes = acct.setdefault("route_status", {})
        new_val = bool(is_open)
        if routes.get(key) != new_val:
            routes[key] = new_val
            _save_profiles(data)


# A copy of the saved route states, by floor and room pair.
get_route_status = SavedDict("route_status").shallow_copy


# Drops the run in progress; nothing is saved when there was none.
def clear_active_run(account_id: str) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        if acct.pop("active_run", None) is not None:
            _save_profiles(data)


# Drops all saved room state of the account.
# That is the cleared rooms, removed areas, story records, routes, scene variables, scene objects and the run in progress.
# Nothing is saved when none of it existed.
def clear_cleared_rooms(account_id: str) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        changed = False
        for _k in ("cleared_room_keys", "removed_areas", "story_records",
                   "route_status", "scene_vars", "scene_objs", "active_run"):
            if acct.pop(_k, None) is not None:
                changed = True
        if changed:
            _save_profiles(data)


# Drops all saved room state of the account and deletes all of its run logs.
def reset_chapter_history(account_id: str) -> None:
    clear_cleared_rooms(account_id)
    clear_run_audit(str(account_id))


# Drops the saved room state of the floors in `floor_maps`, and the story records of the rooms in `room_ids`.
# It then deletes the run log of `scope`, so one part of the story can be played again without touching the rest.
def reset_chapter_scope(account_id: str, scope: str, floor_maps, room_ids=None) -> None:
    account_id = str(account_id)
    floor_maps = {int(f) for f in floor_maps}
    room_ids = {int(r) for r in (room_ids or [])}

    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        changed = False
        cur = acct.get("cleared_room_keys")
        if isinstance(cur, list):
            new = [k for k in cur if _lead_int(k) not in floor_maps]
            if len(new) != len(cur):
                acct["cleared_room_keys"] = new
                changed = True
        for src in ("removed_areas", "route_status", "scene_vars", "scene_objs"):
            d = acct.get(src)
            if not isinstance(d, dict):
                continue
            drop = [k for k in d if k != "tower" and _lead_int(k) in floor_maps]
            for k in drop:
                d.pop(k, None)
                changed = True
        if room_ids:
            sr = acct.get("story_records")
            if isinstance(sr, dict):
                for k in [k for k in sr if _lead_int(k) in room_ids or k in room_ids
                          or (str(k).isdigit() and int(k) in room_ids)]:
                    sr.pop(k, None)
                    changed = True
        if changed:
            _save_profiles(data)
    clear_run_audit(account_id, scope)


# Drops the same saved room state as reset_chapter_scope for `floor_maps` and `room_ids`, but keeps the run log.
# Returns how many entries were dropped.
def reset_floor_scratch(account_id: str, floor_maps, room_ids=None):
    account_id = str(account_id)
    floor_maps = {int(f) for f in floor_maps}
    room_ids = {int(r) for r in (room_ids or [])}

    dropped = 0
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        cur = acct.get("cleared_room_keys")
        if isinstance(cur, list):
            new = [k for k in cur if _lead_int(k) not in floor_maps]
            if len(new) != len(cur):
                dropped += len(cur) - len(new)
                acct["cleared_room_keys"] = new
        for src in ("removed_areas", "route_status", "scene_vars", "scene_objs"):
            d = acct.get(src)
            if not isinstance(d, dict):
                continue
            for k in [k for k in d if k != "tower" and _lead_int(k) in floor_maps]:
                d.pop(k, None)
                dropped += 1
        if room_ids:
            sr = acct.get("story_records")
            if isinstance(sr, dict):
                for k in [k for k in sr if str(k).isdigit() and int(k) in room_ids]:
                    sr.pop(k, None)
                    dropped += 1
        if dropped:
            _save_profiles(data)
    return dropped


# Records that the episode `episode_id` is passed; nothing is written when it was already.
def mark_episode_passed(account_id: str, episode_id: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        passed = set(acct.get("episodes_passed") or [])
        if int(episode_id) not in passed:
            passed.add(int(episode_id))
            acct["episodes_passed"] = sorted(passed)
            _save_profiles(data)


# The ids of the episodes the account passed, as a new list.
get_episodes_passed = SavedIds("episodes_passed").listed
