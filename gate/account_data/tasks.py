# Which newbie and chapter tasks, and which groups of newbie tasks, an account has claimed.

from typing import Optional
from saved_fields import SavedIds
from account_data.base import _load_profiles, _lock, _save_profiles


# Records that the account claimed the newbie task group `task_group_id`.
# The groups are kept as a sorted list, so marking one twice changes nothing.
def mark_newbie_task_group_claimed(account_id: str, task_group_id: Optional[int]) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        claimed = set(acct.get("newbie_task_groups_claimed") or [])
        claimed.add(task_group_id)
        acct["newbie_task_groups_claimed"] = sorted(claimed)
        _save_profiles(data)


# The ids of the newbie task groups the account claimed, as a new list.
get_newbie_task_groups_claimed = SavedIds("newbie_task_groups_claimed").listed


# Records a claimed newbie task; it saves only when the id is new, so a task is never claimed twice.
mark_newbie_task_claimed = SavedIds("newbie_tasks_claimed").claim
# Records a claimed chapter task; it saves only when the id is new, so a task is never claimed twice.
mark_chapter_task_claimed = SavedIds("chapter_tasks_claimed").claim


# The ids of the newbie tasks the account claimed, as a new list.
get_newbie_tasks_claimed = SavedIds("newbie_tasks_claimed").listed
# The ids of the chapter tasks the account claimed, as a new list.
get_chapter_tasks_claimed = SavedIds("chapter_tasks_claimed").listed
