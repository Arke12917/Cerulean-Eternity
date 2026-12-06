# Reads data files: JSON, and tables written as Python literals.

import ast
import json
import os

# The game data the server needs. It is not part of the repository.
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
# Inside it, large tables of game values, one file per table.
TABLES_DIR = os.path.join(DATA_DIR, "tables")


# The contents of the JSON file at `path`. One shared reader, so that every data file is opened the same way (UTF-8).
def read_json(path: str):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


# The JSON file `name` in the data folder, or None after a warning that says what stops working (`effect`).
# So a missing file only empties its part of the server, and every feature words the warning the same way.
# `tag` begins the warning, which the fight server sets to its own, and `flush` writes it out at once.
def read_data_or_warn(name, effect: str, tag: str = "[gate]", flush: bool = False):
    path = os.path.join(DATA_DIR, name)
    try:
        return read_json(path)
    except Exception as error:
        print(f"{tag} WARNING: could not load {path}: {error}; {effect}", flush=flush)
        return None


# The table `name` from gate/data/tables/. Written as Python values because JSON cannot hold number keys, tuples or sets.
def table(name: str):
    with open(os.path.join(TABLES_DIR, name + ".txt"), "r", encoding="utf-8") as handle:
        return ast.literal_eval(handle.read())
