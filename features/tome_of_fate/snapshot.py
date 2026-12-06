# Saving and restoring a Tome of Fate run for Retry, Checkpoint and resuming after the game was closed.
# JSON cannot hold sets, tuples or dictionaries with number keys, so those are saved with a tag.

import gamedata

# The fight session's attributes that make up a run.
# What belongs to the live scene, such as the magics applied to it and the enemies in it, is left out and rebuilt on restore.
FIELDS = gamedata.table("curse_snapshot_fields")


# A value as JSON can hold it. A type it cannot hold raises, so new run state is noticed rather than saved wrong.
def encode(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (set, frozenset)):
        return {"__set": [encode(item) for item in sorted(value, key=repr)]}
    if isinstance(value, tuple):
        return {"__tuple": [encode(item) for item in value]}
    if isinstance(value, list):
        return [encode(item) for item in value]
    if isinstance(value, dict):
        return {"__dict": [[encode(key), encode(item)] for key, item in value.items()]}
    raise TypeError(f"run snapshot cannot hold {type(value).__name__}")


# The value `encode` saved.
def decode(value):
    if isinstance(value, list):
        return [decode(item) for item in value]
    if isinstance(value, dict):
        if "__set" in value:
            return {decode(item) for item in value["__set"]}
        if "__tuple" in value:
            return tuple(decode(item) for item in value["__tuple"])
        if "__dict" in value:
            return {decode(key): decode(item) for key, item in value["__dict"]}
    return value
