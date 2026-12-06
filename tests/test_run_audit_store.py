# Tests of the run log shortening (gate/account_data/run_audit.py) on made-up rows:  python -m unittest discover tests

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gate"))


# A made-up logged row.
def row(row_kind, node=1, floor=None, room=None, **payload):
    found = {"t": 1.0, "k": row_kind, "n": node}
    if floor is not None:
        found["f"] = floor
    if room is not None:
        found["r"] = room
    if payload:
        found["p"] = payload
    return found


# What a shortened log holds, without the times, as (kind, node, floor, room, payload).
def kept(rows):
    return [(r["k"], r.get("n"), r.get("f"), r.get("r"), r.get("p")) for r in rows]


# Shortening a log keeps the newest row of each thing it records.
class CompactRunAuditTest(unittest.TestCase):
    # Puts a made-up log in place of the files and records what is written back.
    # The module is imported here and not at the top, as the other store tests do, so that collecting the tests loads nothing.
    def setUp(self):
        from account_data import run_audit
        self.run_audit = run_audit
        self.log = []
        self.written = []
        for name, stand_in in (("read_run_audit", lambda account, scope: self.log),
                               ("rewrite_run_audit", lambda account, scope, rows: self.written.append(rows))):
            patcher = mock.patch.object(run_audit, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    # A thing recorded twice keeps only its newest row, with the node of that row; the rows come out grouped by kind.
    def test_the_newest_row_of_each_key_is_kept(self):
        self.log = [row("room_cleared", 1, 2, 3), row("scene_var", 1, 2, 3, name="gate", kind="custom", value=1),
                    row("room_cleared", 4, 2, 3), row("scene_var", 5, 2, 3, name="gate", kind="custom", value=2),
                    row("scene_var", 6, name="boss", kind="tower", value=9), row("room_cleared", 7, 1, 1)]
        self.assertEqual(self.run_audit.compact_run_audit("a", "ch1"), (6, 4))
        self.assertEqual(kept(self.written[0]), [
            ("room_cleared", 7, 1, 1, None), ("room_cleared", 4, 2, 3, None),
            ("scene_var", 6, None, None, {"name": "boss", "value": 9, "kind": "tower"}),
            ("scene_var", 5, 2, 3, {"name": "gate", "value": 2, "kind": "custom"})])

    # Rows of a kind that needs a room, or an identifying field, are dropped when they lack it.
    def test_incomplete_rows_are_dropped(self):
        self.log = [row("area_removed", 1, 1, 1), row("area_removed", 1, key="wall"), row("scene_obj", 1, 1, 1),
                    row("event", 1, 1, 1), row("story_record", 1), row("route_status", 1, a=1), row("task", 1),
                    row("room_cleared", 1, 1, 1), row("room_cleared", 2, 1, 1)]
        self.assertEqual(self.run_audit.compact_run_audit("a", "ch1"), (9, 1))
        self.assertEqual(kept(self.written[0]), [("room_cleared", 2, 1, 1, None)])

    # A route is the same either way round, an event without a call is sorted first, and the task is the newest one.
    def test_routes_events_and_task(self):
        self.log = [row("route_status", 1, a=5, b=2, open=1), row("route_status", 2, a=2, b=5, open=0),
                    row("event", 3, 1, 1, ev=8, ca=2), row("event", 3, 1, 1, ev=8), row("task", 4, to=1, desc="x"),
                    row("task", 5, to=2, desc="y"), row("effect_status", 6, 1, 1, effect_name="glow"),
                    row("effect_status", 6, 1, 1, effect_name="glow")]
        self.assertEqual(self.run_audit.compact_run_audit("a", "ch1"), (8, 5))
        self.assertEqual(kept(self.written[0]), [
            ("route_status", 2, None, None, {"a": 2, "b": 5, "open": False}),
            ("effect_status", 6, 1, 1, {"effect_name": "glow"}),
            ("event", 3, 1, 1, {"ev": 8, "ca": None}), ("event", 3, 1, 1, {"ev": 8, "ca": 2}),
            ("task", 5, None, None, {"to": 2, "desc": "y"})])

    # A log that would not get shorter, a log of one row and an unreadable log are left alone.
    def test_nothing_to_shorten(self):
        self.log = [row("room_cleared", 1, 1, 1), row("room_cleared", 1, 1, 2)]
        self.assertIsNone(self.run_audit.compact_run_audit("a", "ch1"))
        self.log = [row("room_cleared", 1, 1, 1)]
        self.assertIsNone(self.run_audit.compact_run_audit("a", "ch1"))
        with mock.patch.object(self.run_audit, "read_run_audit", side_effect=OSError("gone")):
            self.assertIsNone(self.run_audit.compact_run_audit("a", "ch1"))
        self.assertEqual(self.written, [])


if __name__ == "__main__":
    unittest.main()
