# Reads what a reward is made of, from the client's award tables: an award group lists award ids, each award names an item and a count.
# Used by the builders of the activity and task files; the tables come from the client's config through configtree.py.
from typing import Any, Dict, List

import configtree

# The award tables, read on first use ({award group id: {slot: award id}} and {award id: row}).
_GROUPS: Dict[Any, Any] = {}
_AWARDS: Dict[Any, Any] = {}


# Loads the award tables on first use.
def _load() -> None:
    if not _AWARDS:
        _GROUPS.update(configtree.load_table("XLS/award/award_group.lua"))
        _AWARDS.update(configtree.load_table("XLS/award/award.lua"))


# The [item id, count] of one award (an award names one item and its count).
def award_item(award_id: int) -> List[int]:
    _load()
    row = _AWARDS[award_id]
    return [int(row["ItemId"]), int(row.get("Num") or row.get("Limit") or 1)]


# The award rows of group `group_id` in the group's order (empty slots skipped), as the client's award table has them.
def award_rows(group_id: int) -> List[Dict[str, Any]]:
    _load()
    return [_AWARDS[award_id] for _, award_id in sorted((_GROUPS.get(group_id) or {}).items()) if award_id and award_id in _AWARDS]


# The [item id, count] pairs that award group `group_id` gives, in the group's order; empty slots (0) are skipped.
def award_items(group_id: int) -> List[List[int]]:
    _load()
    return [award_item(award_id) for _, award_id in sorted((_GROUPS.get(group_id) or {}).items()) if award_id and award_id in _AWARDS]


# The rows of the task group `group_id` as [(task id, task row, condition row)], in task id order.
def group_tasks(group_id: int) -> List[Any]:
    tasks = configtree.load_table("XLS/condition/task.lua")
    conditions = configtree.load_table("XLS/condition/condition.lua")
    members = configtree.load_table("XLS/condition/task_by_group.lua").get(group_id) or {}
    return [(task_id, tasks[task_id], conditions.get(tasks[task_id]["Condition"][1], {})) for task_id in sorted(members)]


# The tasks of group `group_id` as the server lists them: {"id", "name" (the English description), "kind", the fields the kind names, "items"} in task id order.
# `kinds` maps a condition type to (kind name, {output field: where the value is: a 1-based position in the condition's Param, or "Value"}).
def task_entries(group_id: int, kinds: Dict[int, Any], language: Dict[str, str]) -> List[Dict[str, Any]]:
    out = []
    for task_id, task, condition in group_tasks(group_id):
        kind, fields = kinds[condition["Type"]]
        entry: Dict[str, Any] = {"id": task_id, "name": language.get(str(task["Desc"]), task["Desc"]), "kind": kind}
        for name, place in fields.items():
            entry[name] = condition["Value"] if place == "Value" else condition["Param"][place]
        entry["items"] = award_items(task["Award"])
        out.append(entry)
    return out
