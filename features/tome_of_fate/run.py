# One Tome of Fate run's state on the game server, and its word segments: offers, choices and levels.

from typing import Iterator, Optional

from features.tome_of_fate import run_data as data


# What the game server keeps about the run being played.
class RunState:
    # A connection starts with no run.
    def __init__(self) -> None:
        self.school = None          # the run's sect, picked in the lobby
        self.offer = None           # the segment offer waiting for a choice
        self.offered = False        # whether the opening offer was made, which happens once per run
        self.segments: dict = {}          # segment id -> its chosen branch (0 until chosen) and level
        self.next_offer_uuid = 1    # numbers offers, so a choice names the offer it was made from
        self.phrase_counts: dict = {}     # sect -> word fragments held, as the fight server last counted them
        self.floor = 1              # the floor being played, from 1
        self.quick = None           # a quick clear's saved build, multiple and key cost, or None
        self.quick_awards = None    # the rewards shown after a quick clear

    # Starts a new run with `school`. Offer numbers and fragment counts carry over (on the list of bugs to fix).
    def start(self, school) -> None:
        self.school, self.offer, self.offered, self.segments = school, None, False, {}
        self.floor, self.quick = 1, None

    # The state saved with a run, so that it can be resumed. The names are part of saved accounts.
    def snapshot(self) -> dict:
        return {"school": self.school, "equation_drop": self.offer, "equation_pushed": self.offered,
                "equations": self.segments, "next_equation_uuid": self.next_offer_uuid,
                "phrase_counts": dict(self.phrase_counts or {}), "floor_idx": self.floor}

    # Takes back a saved state. A snapshot without a floor keeps the current one.
    def restore(self, saved: dict) -> None:
        self.school = saved.get("school")
        self.offer = saved.get("equation_drop")
        self.offered = bool(saved.get("equation_pushed"))
        self.segments = dict(saved.get("equations") or {})
        self.next_offer_uuid = int(saved.get("next_equation_uuid") or 1)
        self.phrase_counts = dict(saved.get("phrase_counts") or {})
        if saved.get("floor_idx"):
            self.floor = int(saved["floor_idx"])


# `count` different segments from `pool`, picked by a number made from `seed`, so the same offer repeats.
def _draw(pool: list, count: int, seed: tuple) -> list:
    pool = list(pool)
    return [pool.pop(hash(seed + (index,)) % len(pool)) for index in range(min(count, len(pool)))]


# The sects a segment belongs to.
def _sects(segment_id: int) -> set:
    return {int(row["Sect"]) for row in data.SEGMENTS.get(segment_id, {}).get("Sect", [])}


# The opening offer group of a sect: the fixed group whose segments all belong to it, or None.
def opening_group(sect: int) -> Optional[int]:
    for group_id, group in sorted(data.SEGMENT_GROUPS.items()):
        fixed = group.get("FixedDrop") or []
        if group.get("DropType") == data.FIXED_OFFER and fixed and all(sect in _sects(segment) for segment in fixed):
            return group_id
    return None


# A new offer from a group on ring stage `stage`.
def make_offer(state: RunState, stage: int, group_id: int) -> dict:
    group = data.SEGMENT_GROUPS[group_id]
    number = state.next_offer_uuid
    state.next_offer_uuid += 1
    if group.get("DropType") == data.FIXED_OFFER:
        segments = list(group.get("FixedDrop") or [])
    else:
        segments = _draw(group.get("RandomDrop") or [], int(group.get("DropCount") or 1), (stage, number))
    return {"uuid": number, "group_id": group_id, "drop_equations": segments,
            "refresh_count": int(group.get("RefreshCount") or 0), "select_count": int(group.get("SelectCount") or 1)}


# Takes the segment at `position` (from 1) of the offer numbered `number`. Returns its id, or None if refused.
def select(state: RunState, number: int, position: int) -> Optional[int]:
    offer = state.offer
    if offer is None or offer["uuid"] != number or not 1 <= (position or 0) <= len(offer["drop_equations"]):
        return None
    segment_id = offer["drop_equations"][position - 1]
    state.segments[segment_id] = {"branch_id": 0, "level": 0}
    state.offer = None
    return segment_id


# Redraws a random offer if it has redraws left. Returns (answer, the offer or None).
def refresh(state: RunState, stage: int, number: int) -> tuple[int, Optional[dict]]:
    offer = state.offer
    if offer is None or offer["uuid"] != number or offer["refresh_count"] <= 0:
        return data.REFRESH_REFUSED, None
    group = data.SEGMENT_GROUPS.get(offer["group_id"], {})
    if group.get("DropType") != data.RANDOM_OFFER:
        return data.REFRESH_REFUSED, None
    offer["refresh_count"] -= 1
    offer["drop_equations"] = _draw(group.get("RandomDrop") or [], int(group.get("DropCount") or 1),
                                    (stage, number, offer["refresh_count"]))
    return 0, offer


# Whether the fragments held meet a branch level's needs.
def _met(row: dict, counts: dict) -> bool:
    needed = {int(need["Sect"]): int(need["Count"]) for need in (row.get("Sect") or [])}
    return all(counts.get(sect, 0) >= count for sect, count in needed.items())


# The level the fragments held give a segment.
# With a branch, its highest level whose lower ones are all met; without one, level 1 once any branch's first level is met.
def _reached_level(segment_id: int, segment: dict, counts: dict) -> int:
    if segment["branch_id"]:
        level = 0
        for row in sorted(data.SEGMENT_BRANCHES.get(segment["branch_id"]) or [], key=lambda r: int(r.get("Lv") or 0)):
            if not _met(row, counts):
                break
            level = int(row.get("Lv") or 0)
        return level
    for branch in (data.SEGMENTS.get(segment_id) or {}).get("BranchList") or []:
        first = [row for row in (data.SEGMENT_BRANCHES.get(branch) or []) if int(row.get("Lv") or 0) == 1]
        if first and _met(first[0], counts):
            return 1
    return 0


# Raises segments the fragment `counts` now allow, one at a time. Segments never lose levels.
# Yields (segment id, segment) after raising each, so the caller can announce it before the next.
def raise_levels(state: RunState, counts: dict) -> Iterator[tuple[int, dict]]:
    state.phrase_counts = dict(counts)
    for segment_id, segment in state.segments.items():
        level = _reached_level(segment_id, segment, counts)
        if level > segment["level"]:
            segment["level"] = level
            yield segment_id, segment


# Gives a segment one of its branches. Returns the segment, or None if refused.
def choose_branch(state: RunState, segment_id: int, branch_id: int) -> Optional[dict]:
    segment = state.segments.get(segment_id)
    row = data.SEGMENTS.get(segment_id)
    if segment is None or row is None or branch_id not in (row.get("BranchList") or []):
        return None
    segment["branch_id"] = branch_id
    return segment


# Applies a developer's order to set a segment's level on the branch at `path` (a position from 1). Returns if it could.
# Without a `path`, the segment gets level 1 with no branch, and the ordered level once the player picks one.
def force_level(state: RunState, segment_id: int, level: int, path: int) -> bool:
    segment = state.segments.get(segment_id)
    branches = (data.SEGMENTS.get(segment_id) or {}).get("BranchList") or []
    if segment is None or not branches:
        return False
    if not path:
        segment.update(branch_id=0, level=1, rig_target_level=int(level))
        return True
    if not 1 <= int(path) <= len(branches):
        return False
    segment.update(branch_id=branches[int(path) - 1], level=int(level))
    return True
