# What an account has read or seen: dictionary and album entries, enemy intel, voices and decoration frames.

from saved_fields import SavedIds
from account_data.base import _load_profiles, _lock, _save_profiles


# Records that the world dictionary entry `dic_id` is unlocked for the account.
# The ids are kept as a sorted list, so unlocking one twice changes nothing.
def mark_world_dic_unlocked(account_id: str, dic_id: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        unlocked = set(acct.get("world_dic_unlocked_ids") or [])
        unlocked.add(dic_id)
        acct["world_dic_unlocked_ids"] = sorted(unlocked)
        _save_profiles(data)


# The ids of the world dictionary entries the account unlocked, as a new list.
get_world_dic_unlocked_ids = SavedIds("world_dic_unlocked_ids").listed
# Records that the account read a world dictionary entry; it saves every time, as read marks do.
mark_world_dic_read = SavedIds("world_dic_read_ids").mark
# The ids of the world dictionary entries the account read, as a new list.
get_world_dic_read_ids = SavedIds("world_dic_read_ids").listed
# Records that the account read an album entry; it saves every time, as read marks do.
mark_album_read = SavedIds("album_read_ids").mark
# The ids of the album entries the account read, as a new list.
get_album_read_ids = SavedIds("album_read_ids").listed
# Records that the account read an equipment archive entry; it saves every time, as read marks do.
mark_equip_archive_read = SavedIds("equip_archive_read_ids").mark
# The ids of the equipment archive entries the account read, as a new list.
get_equip_archive_read_ids = SavedIds("equip_archive_read_ids").listed


# Saves the decoration frames the account placed in `frame_placements`.
# They replace the earlier ones, so the saved list is exactly what was sent.
def set_chartlet_frames(account_id: str, frame_placements: list) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        acct["chartlet_frames"] = list(frame_placements or [])
        _save_profiles(data)


# The decoration frames the account placed, as a new list.
get_chartlet_frames = SavedIds("chartlet_frames").listed


# The ids of the extra chartlets (decoration pieces) the account was given, as whole numbers.
def get_extra_chartlets(account_id: str) -> list:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        return [int(x) for x in (acct.get("extra_chartlets") or [])]


# Gives the account the extra chartlet `chartlet_id`.
# Returns False when it already had it, so the caller can tell a new one from a repeat.
def add_extra_chartlet(account_id: str, chartlet_id: int) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        owned = [int(x) for x in (acct.get("extra_chartlets") or [])]
        if int(chartlet_id) in owned:
            return False
        owned.append(int(chartlet_id))
        acct["extra_chartlets"] = owned
        _save_profiles(data)
        return True


# Records that the account read an enemy intel entry; it saves every time, as read marks do.
mark_enemy_intel_read = SavedIds("enemy_intel_read_ids").mark
# The ids of the enemy intel entries the account read, as a new list.
get_enemy_intel_read_ids = SavedIds("enemy_intel_read_ids").listed


# Records that the account met the enemy `enemy_id`.
# Returns True only the first time, so the caller can tell a first meeting from a repeat.
def mark_enemy_encountered(account_id: str, enemy_id: int) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        encountered = set(acct.get("enemy_encountered_ids") or [])
        if enemy_id in encountered:
            return False
        encountered.add(enemy_id)
        acct["enemy_encountered_ids"] = sorted(encountered)
        _save_profiles(data)
        return True


# The ids of the enemies the account met, as a new list.
get_encountered_enemy_ids = SavedIds("enemy_encountered_ids").listed
# Records that the account read a story recap entry; it saves every time, as read marks do.
mark_story_recap_read = SavedIds("story_recap_read_ids").mark
# The ids of the story recap entries the account read, as a new list.
get_story_recap_read_ids = SavedIds("story_recap_read_ids").listed
# Records that the account read a Concern Net entry; it saves every time, as read marks do.
mark_concern_net_read = SavedIds("concern_net_read_ids").mark
# The ids of the Concern Net entries the account read, as a new list.
get_concern_net_read_ids = SavedIds("concern_net_read_ids").listed
# Records that the account read a character voice entry; it saves every time, as read marks do.
mark_buddy_voice_read = SavedIds("buddy_voice_read_ids").mark
# Records that the account read a character archive entry; it saves every time, as read marks do.
mark_buddy_archive_read = SavedIds("buddy_archive_read_ids").mark
# The ids of the character archive entries the account read, as a new list.
get_buddy_archive_read_ids = SavedIds("buddy_archive_read_ids").listed
# The ids of the character voice entries the account read, as a new list.
get_buddy_voice_read_ids = SavedIds("buddy_voice_read_ids").listed
