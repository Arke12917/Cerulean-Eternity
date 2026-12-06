# Going through room scripts, which nest events, actions and conditions as deeply as they need.

from typing import Iterator


# Every table anywhere in `roots`, each before its own contents.
# Later roots and later values come first, an order some tables built from scripts keep.
def parts(*roots) -> Iterator[dict]:
    waiting = list(roots)
    while waiting:
        part = waiting.pop()
        if isinstance(part, dict):
            yield part
            waiting.extend(part.values())
        elif isinstance(part, list):
            waiting.extend(part)


# Every action under `node` (the entries of every "Actions" list with a type), in the script's order.
def actions(node) -> Iterator[dict]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "Actions" and isinstance(value, list):
                for action in value:
                    if isinstance(action, dict) and "Type" in action:
                        yield action
                    yield from actions(action)
            else:
                yield from actions(value)
    elif isinstance(node, list):
        for item in node:
            yield from actions(item)


# A timeline's path as it can be compared, without a leading "Root/" or any spaces.
# The game's reports and its scripts write those differently. "" for anything that is not text.
def timeline_key(path: str) -> str:
    if not isinstance(path, str):
        return ""
    path = path.lstrip("/")
    if path.startswith("Root/"):
        path = path[5:]
    return "".join(path.split())
