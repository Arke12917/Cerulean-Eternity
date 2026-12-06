# Tests the notice tool (tools/notice_admin.py): Markdown to rich text, and the two notice files it edits.

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import support  # noqa: F401  (puts the server code on the import path)

# The folder of the tool under test.
TOOLS = os.path.join(support.ROOT, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import notice_admin

# A small made-up release note: a title, two sections with nested bullets, a note and a plain line.
SAMPLE = """Release 1.0:


Added a thing:

* First (NEW)

  * Nested one
    * Deeper (unreleased/unfinished)
* Note: be careful


A plain line.
"""


# Tests of the Markdown to rich text conversion.
class RichTextTests(unittest.TestCase):
    # The first line is the title without its colon, a heading is bold and coloured, and bullets are indented by their nesting.
    def test_title_headings_and_bullets(self):
        title, text = notice_admin.markdown_to_rich(SAMPLE)
        self.assertEqual(title, "Release 1.0")
        lines = text.split("\n")
        self.assertEqual(lines[0], "<b><color=%s>Added a thing:</color></b>" % notice_admin.HEADING_COLOUR)
        self.assertTrue(lines[1].startswith("<indent=2%>• First "))
        self.assertIn("<indent=6%>- Nested one</indent>", lines)
        self.assertTrue(any(line.startswith("<indent=10%>- Deeper") for line in lines))

    # NEW, unreleased and unfinished are coloured, and a note is italic.
    def test_words_are_coloured(self):
        _, text = notice_admin.markdown_to_rich(SAMPLE)
        self.assertIn("<color=%s>NEW</color>" % notice_admin.NEW_COLOUR, text)
        self.assertIn("<color=%s>unreleased</color>" % notice_admin.UNRELEASED_COLOUR, text)
        self.assertIn("<i>Note: be careful</i>", text)

    # Two blank lines in the source are a section break (one blank line out); a single blank line is only spacing.
    def test_section_breaks(self):
        _, text = notice_admin.markdown_to_rich(SAMPLE)
        self.assertIn("\n\nA plain line.", text)
        self.assertNotIn("\n\n\n", text)
        self.assertNotIn("Added a thing:</color></b>\n\n", text)

    # A `<` in a notice text would start a rich-text tag, so it is refused.
    def test_angle_bracket_is_refused(self):
        with self.assertRaises(ValueError):
            notice_admin.markdown_to_rich("Title:\n\n* a <b> tag\n")


# Tests of the two notice files.
class NoticeFileTests(unittest.TestCase):
    # Adding a CDN notice from a Markdown file writes the entry the client reads, and removing it empties the list again.
    def test_cdn_add_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "note.md")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write(SAMPLE)
            target = os.path.join(tmp, "release", "maintenance_notice.json")
            with mock.patch.object(notice_admin, "CDN_NOTICES", target):
                notice_admin.main(["cdn-add-md", source])
                with open(target, encoding="utf-8") as handle:
                    items = json.load(handle)
                self.assertEqual([i["title"] for i in items], ["Release 1.0"])
                self.assertEqual((items[0]["paging"], items[0]["game_paging"]), (2, 2))
                self.assertEqual((items[0]["is_show_game"], items[0]["limit_platform"]), (2, 1))
                notice_admin.main(["cdn-remove", "0"])
                with open(target, encoding="utf-8") as handle:
                    self.assertEqual(json.load(handle), [])

    # A server notice gets the next number, ends never when no days are given, and is removed by its number.
    def test_server_notice_add_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "notices.json")
            with mock.patch.object(notice_admin, "SERVER_NOTICES", target):
                notice_admin.main(["add", "Hello", "Line one\nLine two"])
                notice_admin.main(["add", "Again", "x"])
                with open(target, encoding="utf-8") as handle:
                    notices = json.load(handle)["notices"]
                self.assertEqual([n["uuid"] for n in notices], [1, 2])
                self.assertEqual(notices[0]["content"], "Line one\nLine two")
                self.assertEqual(notices[0]["end_time"], notice_admin.NEVER_ENDS)
                notice_admin.main(["remove", "1"])
                with open(target, encoding="utf-8") as handle:
                    self.assertEqual([n["uuid"] for n in json.load(handle)["notices"]], [2])


if __name__ == "__main__":
    unittest.main()
