# Shared by the builder modules that list their files in a FILES table: writes each file below the gate folder that build.py names.
# FILES is {file below gate/: {top-level key: reader}}; the key "" means the reader gives the whole file.
from typing import Any, Callable, Dict
import json
import os

import configtree

# The folder the files are written to.
GATE = os.path.join(configtree.ROOT, "gate")


# Writes every file of `files`; returns how many were written.
def write_files(files: Dict[str, Dict[str, Callable[[], Any]]]) -> int:
    for name, parts in files.items():
        data = parts[""]() if "" in parts else {wrap: reader() for wrap, reader in parts.items()}
        path = os.path.join(GATE, name.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
    return len(files)


# The values of a table that is a list or a table keyed 1..n, in key order.
def listed(value: Any) -> Any:
    return [value[k] for k in sorted(value)] if isinstance(value, dict) else list(value or [])
