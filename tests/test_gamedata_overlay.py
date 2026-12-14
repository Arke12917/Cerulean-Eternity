# Tests the overlays of tools/gamedata (overlay.py): the hand-written fields that are added to a built data file.

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "gamedata"))
import overlay  # noqa: E402

# A built file: a plain field and a list of rows told apart by "id".
BUILT = {"group_id": 7, "tasks": [{"id": 1, "target": 5}, {"id": 2, "target": 9}]}
MATCH = {"tasks": "id"}


class OverlayTest(unittest.TestCase):
    # Added fields land on the row with the same id, and the built values stay.
    def test_adds_fields_to_matching_rows(self):
        merged = overlay.merge(BUILT, {"label": "x", "tasks": [{"id": 2, "note": "n"}]}, MATCH)
        self.assertEqual(merged["label"], "x")
        self.assertEqual(merged["tasks"], [{"id": 1, "target": 5}, {"id": 2, "target": 9, "note": "n"}])
        self.assertNotIn("label", BUILT)

    # An overlay that repeats a built value is accepted; one that changes it is refused.
    def test_never_changes_a_built_value(self):
        self.assertEqual(overlay.merge(BUILT, {"group_id": 7}, MATCH), BUILT)
        with self.assertRaises(ValueError):
            overlay.merge(BUILT, {"group_id": 8}, MATCH)
        with self.assertRaises(ValueError):
            overlay.merge(BUILT, {"tasks": [{"id": 1, "target": 6}]}, MATCH)

    # An overlay row that no built row matches means the overlay is out of date.
    def test_refuses_a_row_the_build_lacks(self):
        with self.assertRaises(ValueError):
            overlay.merge(BUILT, {"tasks": [{"id": 3, "note": "n"}]}, MATCH)

    # difference() finds what a hand-made file has beyond the built one, and merging it back gives the hand-made file.
    def test_difference_round_trips(self):
        other = {"group_id": 7, "label": "x", "tasks": [{"id": 1, "target": 5, "note": "a"}, {"id": 2, "target": 9}]}
        left = overlay.difference(BUILT, other, MATCH)
        self.assertEqual(left, {"label": "x", "tasks": [{"id": 1, "note": "a"}]})
        self.assertEqual(overlay.merge(BUILT, left, MATCH), other)
        self.assertIsNone(overlay.difference(other, other, MATCH))

    # replace() writes the override over a built value, and finds rows through the match table like merge() does.
    def test_replace_writes_over_built_values(self):
        replaced = overlay.replace(BUILT, {"group_id": 8, "tasks": [{"id": 1, "target": 6}]}, MATCH)
        self.assertEqual(replaced, {"group_id": 8, "tasks": [{"id": 1, "target": 6}, {"id": 2, "target": 9}]})
        self.assertEqual(BUILT["group_id"], 7)
        with self.assertRaises(ValueError):
            overlay.replace(BUILT, {"tasks": [{"id": 3, "target": 1}]}, MATCH)

    # apply() applies the overlay file of a data file: added fields, then the override; an override without a reason stops the build.
    def test_apply_needs_a_reason_for_an_override(self):
        with tempfile.TemporaryDirectory() as folder:
            gate, source = os.path.join(folder, "gate"), os.path.join(folder, "overlays")
            os.makedirs(gate)
            os.makedirs(source)
            with open(os.path.join(gate, "file.json"), "w", encoding="utf-8") as handle:
                json.dump(BUILT, handle)
            saved, overlay.OVERLAY_DIR = overlay.OVERLAY_DIR, source
            try:
                with open(os.path.join(source, "file.json"), "w", encoding="utf-8") as handle:
                    json.dump({"match": MATCH, "add": {"label": "x"}, "override": {"set": {"group_id": 8}}}, handle)
                with self.assertRaises(ValueError):
                    overlay.apply(gate, "file.json")
                with open(os.path.join(source, "file.json"), "w", encoding="utf-8") as handle:
                    json.dump({"match": MATCH, "add": {"label": "x"}, "override": {"reason": "the server needs 8", "set": {"group_id": 8}}}, handle)
                self.assertTrue(overlay.apply(gate, "file.json"))
                with open(os.path.join(gate, "file.json"), encoding="utf-8") as handle:
                    result = json.load(handle)
                self.assertEqual((result["label"], result["group_id"]), ("x", 8))
                self.assertFalse(overlay.apply(gate, "other.json"))
            finally:
                overlay.OVERLAY_DIR = saved


if __name__ == "__main__":
    unittest.main()
