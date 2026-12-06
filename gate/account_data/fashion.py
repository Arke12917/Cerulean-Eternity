# The outfits of an account: the ones it wears, the ones it owns and the probation outfits it claimed.

from typing import Optional
from saved_fields import SavedIds
from account_data.base import _load_profiles, _lock, _save_profiles, load_profile, update_profile


# Saves that hero `buddy_id` wears the outfit `fashion_id`.
# It writes only when the outfit changes, so wearing the same one again costs nothing.
def set_worn_fashion(account_id, buddy_id, fashion_id) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        worn = acct.setdefault("worn_fashions", {})
        if worn.get(str(buddy_id)) != fashion_id:
            worn[str(buddy_id)] = fashion_id
            _save_profiles(data)


# The outfit each hero wears, as a table from hero id to outfit id.
# An entry that is not a whole number is skipped, so one bad entry does not hide the rest.
def get_worn_fashions(account_id: str):
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        raw = (data.get(account_id) or {}).get("worn_fashions") or {}
    out = {}
    for k, v in raw.items():
        try:
            out[int(k)] = int(v)
        except (ValueError, TypeError):
            continue
    return out


# Saves the weapon outfit `fashion_id` worn on weapons of the type `sub_type`; an empty id takes the outfit off.
# It writes only when something changed.
def set_worn_weapon_fashion(account_id: str, sub_type, fashion_id) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        worn = acct.setdefault("worn_weapon_fashions", {})
        key = str(sub_type)
        if fashion_id:
            changed = worn.get(key) != fashion_id
            worn[key] = fashion_id
        else:
            changed = worn.pop(key, None) is not None
        if changed:
            _save_profiles(data)


# The weapon outfit worn on each weapon type, as a table from weapon type to outfit id.
# An entry that is not a whole number is skipped, so one bad entry does not hide the rest.
def get_worn_weapon_fashions(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        raw = (data.get(account_id) or {}).get("worn_weapon_fashions") or {}
    out = {}
    for k, v in raw.items():
        try:
            out[int(k)] = int(v)
        except (ValueError, TypeError):
            continue
    return out


# Saves the hub background (scene fashion) `fashion_id` that the account wears.
def set_worn_scene_fashion(account_id: str, fashion_id: int) -> None:
    update_profile(account_id, worn_scene_fashion=int(fashion_id))


# The hub background (scene fashion) the account wears, or None when it has none or the saved value is bad.
def get_worn_scene_fashion(account_id: str) -> Optional[int]:
    v = (load_profile(account_id) or {}).get("worn_scene_fashion")
    try:
        return int(v) if v is not None else None
    except (ValueError, TypeError):
        return None


# Records that the outfit trial `activity_id` was claimed for the argument `activity_arg`.
# It writes only when the argument is new, so a claim cannot be made twice.
def mark_fashion_probation_claimed(account_id: str, activity_id, activity_arg) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        claims = acct.setdefault("fashion_probation_claimed", {})
        key = str(activity_id)
        args = set(claims.get(key) or [])
        if int(activity_arg) not in args:
            args.add(int(activity_arg))
            claims[key] = sorted(args)
            _save_profiles(data)


# The arguments of the outfit trial `activity_id` that the account claimed, as a set.
def get_fashion_probation_claimed(account_id: str, activity_id) -> set:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        claims = acct.get("fashion_probation_claimed") or {}
        return set(claims.get(str(activity_id)) or [])


# The ids of the outfits the account owns, as a new list.
get_owned_fashion_ids = SavedIds("owned_fashion_ids").listed


# Gives the account the outfit `fashion_id`.
# The ids are kept as a sorted list of whole numbers, so giving one twice changes nothing.
def add_owned_fashion(account_id: str, fashion_id: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        owned = set(acct.get("owned_fashion_ids") or [])
        owned.add(int(fashion_id))
        acct["owned_fashion_ids"] = sorted(owned)
        _save_profiles(data)
