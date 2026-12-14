# Builds gate/data/popup_nodes.json: the story node each login pop-up window waits for.
# The tables come from the client's own config, read through configtree.py; the file is written below the gate folder that build.py names.
from typing import Any, Dict
import json
import os

import configtree

# The file this builder writes.
OUT = os.path.join(configtree.ROOT, "gate", "data", "popup_nodes.json")
# The condition type "story node finished"; Param 1 is the node.
# The client never checks a window's condition itself (PopupWindowMgr:pop_up): the real server only sends the windows whose condition holds.
NODE_FINISHED = 1083


# {window id: the node that must be finished} for the windows with such a condition; the other windows are not listed and are sent as before.
def build() -> Dict[str, int]:
    widgets = configtree.load_table("XLS/pop_widget/pop_widget.lua")
    conditions = configtree.load_table("XLS/condition/condition.lua")
    result = {}
    for widget_id, row in widgets.items():
        for condition_id in (row.get("Condition") or {}).values():
            condition = conditions.get(condition_id) or {}
            if condition.get("Type") == NODE_FINISHED:
                result[str(widget_id)] = condition["Param"][1]
    return result


if __name__ == "__main__":
    nodes = build()
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump({"windows": nodes}, handle, sort_keys=True)
    print(len(nodes), "windows ->", OUT)
