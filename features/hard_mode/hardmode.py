# Hard-mode story chapters.

import os

import state_store
import gamedata

# The hard mode stages, taken from the game's own config.
_PATH = os.path.join(gamedata.DATA_DIR, "hardmode", "stages.json")
# The hard mode chapters, their points and the stages.
DATA = gamedata.read_json(_PATH)

# Hard chapter id -> its details, among them its point ids; there are eight, each linked from its normal chapter.
CHAPTERS = {int(k): v for k, v in DATA["chapters"].items()}
# Point id -> its star conditions and star rewards, among other details, for the points that have stages.
POINTS = {int(k): v for k, v in DATA["points"].items() if k in DATA["stages"]}
# Point id -> the hard chapter it belongs to.
CHAPTER_OF_POINT = {pid: cid for cid, c in CHAPTERS.items() for pid in c["point_ids"] if pid in POINTS}


# The stage routes of the hard points: the side story route of each, with its star conditions and rewards.
# The floors, rooms and gates of a point are those of an ordinary stage, so the side story machine runs them.
def routes() -> dict:
    from features.story_data import sidestory
    out = {}
    side = sidestory.routes()
    for pid, p in POINTS.items():
        base = dict(side[pid])
        base.update(star_conditions=[dict(c, arg=list(c["arg"])) for c in p["stars"]], hardmode=True, parent_chapter_id=CHAPTER_OF_POINT[pid], star_rewards=p["star_rewards"])
        out[pid] = base
    return out


# The hard mode record of the account, with the table of its points there.
def load(account_id: str) -> dict:
    s = state_store.get_hardmode(account_id)
    s.setdefault("points", {})
    return s


# Stores the hard mode record `s` of the account.
def save(account_id: str, s: dict) -> None:
    state_store.set_hardmode(account_id, s)


# The record of the point `point_id` in `s`: its stars as a bit mask and how often it was cleared; zeros for a new point.
def rec(s: dict, point_id: int) -> dict:
    return s["points"].get(str(point_id)) or {"star": 0, "clears": 0}


# How many stars the point `point_id` has in `s`.
def star_count(s, point_id):
    return bin(int(rec(s, point_id)["star"])).count("1")


# Adds a clear of the point `point_id` with the stars `mask` to `s`.
# The stars only grow, and the bits that are new pay their one-time reward.
# Returns the new bits and the rewards as item and count pairs.
def record_result(s: dict, point_id: int, mask: int) -> dict:
    p = POINTS[point_id]
    r = s["points"].setdefault(str(point_id), {"star": 0, "clears": 0})
    old = int(r["star"])
    new_bits = [i for i in range(len(p["stars"])) if (mask >> i) & 1 and not (old >> i) & 1]
    r["star"] = old | int(mask)
    r["clears"] = int(r["clears"]) + 1
    rewards = []
    for i in new_bits:
        if i < len(p["star_rewards"]):
            rewards.extend([list(x) for x in p["star_rewards"][i]["items"]])
    return {"new_bits": new_bits, "rewards": rewards}


# The hard chapters in the form the game lists them, each with its points.
# A point shows which of its stars it has once it was cleared, and a chapter is complete when all its points were.
def entries(s: dict) -> list:
    out = []
    for cid, c in sorted(CHAPTERS.items()):
        eps = []
        for pid in c["point_ids"]:
            if pid not in POINTS:
                continue
            r = rec(s, pid)
            cleared = int(r["clears"]) > 0
            eps.append({"id": pid, "chapter_id": cid, "complete_cnt": int(r["clears"]), "daily_challenge_cnt": 0, "buy_challenge_cnt": 0, "history_max_floor": 0,
                        "star_staing_state": [1 if (int(r["star"]) >> i) & 1 else 0 for i in range(len(POINTS[pid]["stars"]))] if cleared else []})
        out.append({"id": cid, "dp": 0, "dp_list": [], "episode_list": eps, "complete": bool(eps) and all(e["complete_cnt"] > 0 for e in eps)})
    return out
