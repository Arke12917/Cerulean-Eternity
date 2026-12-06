# Test tool: fills the combo meter of live fight sessions on request.

import json
import os
import gamedata

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "combo_push.json")


def current():
    try:
        d = gamedata.read_json(_PATH)
        return int(d.get("seq") or 0), max(0, min(1000, int(d.get("amount") or 0)))
    except Exception:
        return 0, 0


def request(amount):
    seq, _ = current()
    with open(_PATH, "w", encoding="utf-8") as f:
        json.dump({"seq": seq + 1, "amount": max(0, min(1000, int(amount)))}, f)
    return seq + 1
