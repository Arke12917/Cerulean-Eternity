# Server clock with an optional test offset, used in place of the time module.

import os
import time as _time
import gamedata

# The test rig file beside the code, where the clock offset is set.
# It is optional, and the clock runs on real time without it.
_RIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_rig.json")
# The offset read from the rig file and the modification time of the file it came from.
# It saves reading the file on every call, because the clock is asked often.
_cache = {"mtime": None, "offset": 0.0}


# The seconds the test rig adds to the clock, 0 when there is no rig file.
# The file is read again when its modification time changes, so no restart is needed.
# The days, weeks and seconds of the "clock" entry add up.
def offset():
    try:
        mtime = os.stat(_RIG_PATH).st_mtime
    except OSError:
        _cache.update(mtime=None, offset=0.0)
        return 0.0
    if mtime != _cache["mtime"]:
        off = 0.0
        try:
            c = (gamedata.read_json(_RIG_PATH) or {}).get("clock") or {}
            off = float(c.get("offset_days", 0)) * 86400 + float(c.get("offset_weeks", 0)) * 7 * 86400 + float(c.get("offset_seconds", 0))
        except Exception as e:
            print(f"[clock] could not read {_RIG_PATH}: {e}", flush=True)
        _cache.update(mtime=mtime, offset=off)
        if off:
            print(f"[clock] test offset active: {off / 86400:+.3f} days", flush=True)
    return _cache["offset"]


# The current time in seconds, moved by the test offset; the gate uses it where it would use time.time.
def time() -> float:
    return _time.time() + offset()


# Hands every other name of the time module (sleep, gmtime, monotonic and so on) to the real one.
def __getattr__(name: str):
    return getattr(_time, name)
