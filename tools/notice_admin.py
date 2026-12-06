# Manages the notices players see: the hub's Notice window and the title screen's announcement.
# There are two kinds, kept in two places.
# Server notices are pushed by the game server at login and are kept in `gate/data/notices.json`.
# The server re-reads that file at every login, so a change needs no restart.
# CDN notices are fetched by the game from the update server.
# The update server serves `resource-server/notice/release/maintenance_notice.json`, and reads that file for every request.
# Both show in the hub's Notice window, and the CDN ones are also what the title screen's Notice button opens.
# The text of a notice goes into a TextMeshPro text object.
# So it may carry TextMeshPro rich-text tags such as <b>, <color=#RRGGBB>, <i> and <indent=N%>.
# `cdn-add-md` turns a Markdown file (headings, `*` bullets, nested bullets) into such text.
# Usage: python notice_admin.py <command> [arguments]; each command prints its own help with -h.
from typing import Any, Dict, List, Optional, Tuple
import argparse
import json
import os
import re
import time

# The folder this repository lives in.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The file of the server notices.
SERVER_NOTICES = os.path.join(ROOT, "gate", "data", "notices.json")
# The file of the CDN notices.
CDN_NOTICES = os.path.join(ROOT, "resource-server", "notice", "release", "maintenance_notice.json")
# The end time of a server notice that never ends: 2100-01-01 in unix seconds.
NEVER_ENDS = 4102444800
# How long before now a new server notice starts, so it shows at once even when clocks differ a little.
START_MARGIN = 60
# The notice window's tabs: the client's own numbers for the Activity and System tab.
TABS = {"activity": 1, "system": 2}
# The value of `is_show_game` that makes the CN and iOS title screen list a notice, whatever its tab.
# Those clients (the TSI SDK) do not filter by tab.
# They list a notice only when this is 2, or when it has game_paging 6 and limit_platform 1.
# The Global client (the Hive SDK) filters by `paging` and ignores both.
SHOW_IN_LOGIN = 2
# The value of `limit_platform` that means every channel; the client's own number for it.
ALL_CHANNELS = 1
# The colour of a heading in rich text: the light blue of the game's title screen.
HEADING_COLOUR = "#6EC1F5"
# The colour of the word NEW in rich text.
NEW_COLOUR = "#7DDB7D"
# The colour of the words unreleased and unfinished in rich text.
UNRELEASED_COLOUR = "#E8B04B"
# The left indent of a nested bullet in percent of the text width: the first level, then this much more per further level.
INDENT_FIRST = 2
# The extra indent per further level.
INDENT_STEP = 4
# The mark in front of a first-level bullet and in front of the deeper ones.
BULLET_TOP = "•"
# The mark of the deeper levels: a plain dash, which every font has.
BULLET_DEEP = "-"
# How many spaces one level of nesting takes in the Markdown source.
SOURCE_INDENT = 2
# How many blank lines in a row in the source mark a new section.
SECTION_GAP = 2
# One line of the Markdown source: (nesting level, text), where level -1 is a plain paragraph line.
Line = Tuple[int, str]


# The lines of a Markdown file as (level, text) pairs, with one entry of (-1, "") for a section break.
# Two or more blank lines in a row are a section break and a single blank line is only spacing.
def read_lines(markdown: str) -> List[Line]:
    lines: List[Line] = []
    blanks = 0
    for raw in markdown.replace("\r\n", "\n").split("\n"):
        if not raw.strip():
            blanks += 1
            continue
        if blanks >= SECTION_GAP and lines:
            lines.append((-1, ""))
        blanks = 0
        bullet = re.match(r"^( *)[*-] +(.*)$", raw)
        lines.append(((len(bullet.group(1)) // SOURCE_INDENT, bullet.group(2).strip()) if bullet else (-1, raw.strip())))
    return lines


# The text with its NEW, unreleased and unfinished words coloured.
# A `<` in the text would start a tag, so it is refused.
def colour_words(text: str) -> str:
    if "<" in text:
        raise ValueError("a notice text may not contain '<': %r" % text)
    text = re.sub(r"\bNEW\b", "<color=%s>NEW</color>" % NEW_COLOUR, text)
    return re.sub(r"\b(unreleased|unfinished)\b", r"<color=%s>\1</color>" % UNRELEASED_COLOUR, text)


# One source line as rich text.
# A bullet becomes an indented line with a mark, and a paragraph that ends in a colon becomes a bold heading.
# A line that starts with Note: is italic.
def rich_line(level: int, text: str) -> str:
    text = colour_words(text)
    if text.startswith("Note:"):
        text = "<i>%s</i>" % text
    if level >= 0:
        mark = BULLET_TOP if level == 0 else BULLET_DEEP
        indent = INDENT_FIRST + INDENT_STEP * level
        return "<indent=%d%%>%s %s</indent>" % (indent, mark, text)
    if text.endswith(":"):
        return "<b><color=%s>%s</color></b>" % (HEADING_COLOUR, text)
    return text


# The rich text of a Markdown file, and its title (the first line, without its colon).
def markdown_to_rich(markdown: str) -> Tuple[str, str]:
    lines = read_lines(markdown)
    title = lines[0][1].rstrip(":").strip()
    body = [("" if text == "" and level == -1 else rich_line(level, text)) for level, text in lines[1:]]
    return title, "\n".join(body).strip("\n")


# The JSON file at `path`, or `default` when it is not there.
def load(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# Writes `data` as JSON to `path` through a temporary file, so the running server never reads half a file.
def save(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


# A CDN notice entry in the shape the client reads.
def cdn_entry(title: str, content: str, tab: str, picture: str, sort_id: int) -> Dict[str, Any]:
    return {"paging": TABS[tab], "game_paging": TABS[tab], "is_show_game": SHOW_IN_LOGIN, "limit_platform": ALL_CHANNELS,
            "title": title, "content": content, "picture": picture, "sort_id": sort_id}


# Prints the CDN notices numbered from 0.
def print_cdn(items: List[Dict[str, Any]]) -> None:
    for number, item in enumerate(items):
        print(number, "|", "activity" if item["game_paging"] == TABS["activity"] else "system", "|", item["title"])
    print(len(items), "CDN notice(s)")


# Handles the three CDN commands.
def run_cdn(args: argparse.Namespace) -> None:
    items = load(CDN_NOTICES, [])
    if args.command == "cdn-add":
        items.append(cdn_entry(args.title, args.content.replace("\\n", "\n"), args.tab, args.picture, args.sort))
    elif args.command == "cdn-add-md":
        with open(args.file, encoding="utf-8") as handle:
            title, content = markdown_to_rich(handle.read())
        items.append(cdn_entry(title, content, args.tab, args.picture, args.sort))
    elif args.command == "cdn-remove":
        items.pop(args.index)
    print_cdn(items)
    if args.command != "cdn-list":
        save(CDN_NOTICES, items)


# Handles the three server notice commands.
def run_server(args: argparse.Namespace) -> None:
    doc = load(SERVER_NOTICES, {"notices": []})
    if args.command == "list":
        for n in doc["notices"]:
            print(n["uuid"], "|", n["title"], "|", time.strftime("%Y-%m-%d", time.gmtime(n["start_time"])), "->", time.strftime("%Y-%m-%d", time.gmtime(n["end_time"])))
        print(len(doc["notices"]), "notice(s)")
        return
    if args.command == "add":
        now = int(time.time())
        uuid = max([n["uuid"] for n in doc["notices"]] + [0]) + 1
        end = now + args.days * 86400 if args.days else NEVER_ENDS
        doc["notices"].append({"uuid": uuid, "title": args.title, "content": args.content.replace("\\n", "\n"),
                               "start_time": now - START_MARGIN, "end_time": end, "jump_image": args.image})
        print("added", uuid)
    else:
        before = len(doc["notices"])
        doc["notices"] = [n for n in doc["notices"] if n["uuid"] != args.uuid]
        print("removed" if len(doc["notices"]) < before else "not found", args.uuid)
    save(SERVER_NOTICES, doc)


# Adds the arguments the three CDN add commands share: tab, picture and sort number.
def add_cdn_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--tab", choices=sorted(TABS), default="system")
    parser.add_argument("--picture", default="", help="the banner's file name (put the file in resource-server/notice/release/)")
    parser.add_argument("--sort", type=int, default=1)


# The command line: the server notice commands and the CDN ones.
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage the hub's server notices and the CDN notices")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list the server notices")
    add = sub.add_parser("add", help="add a server notice (use \\n for line breaks)")
    add.add_argument("title")
    add.add_argument("content")
    add.add_argument("--days", type=int, default=0, help="visible for N days (0 = no end)")
    add.add_argument("--image", default="", help="a bundled texture path such as Notice/Notice_banner_csys")
    remove = sub.add_parser("remove", help="remove a server notice")
    remove.add_argument("uuid", type=int)
    sub.add_parser("cdn-list", help="list the CDN notices")
    cdn_add = sub.add_parser("cdn-add", help="add a CDN notice (use \\n for line breaks, rich-text tags allowed)")
    cdn_add.add_argument("title")
    cdn_add.add_argument("content")
    add_cdn_options(cdn_add)
    cdn_md = sub.add_parser("cdn-add-md", help="add a CDN notice from a Markdown file (its first line is the title)")
    cdn_md.add_argument("file")
    add_cdn_options(cdn_md)
    sub.add_parser("cdn-remove", help="remove a CDN notice by its number").add_argument("index", type=int)
    return parser


# Runs the command named on the command line.
def main(argv: Optional[List[str]] = None) -> None:
    args = build_parser().parse_args(argv)
    (run_cdn if args.command.startswith("cdn-") else run_server)(args)


if __name__ == "__main__":
    main()
