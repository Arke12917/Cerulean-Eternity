# Who ranks where on each board, from every account's saved best results.

from typing import Callable, NamedTuple, Optional

import clock
from features.leaderboards import cache
from features.roster import potential_toggle
from features.seer_level import seer
import state_store
from core import directory
from features.friends import cards
from features.multiverse import rules as multiverse

# Board names the game sends, followed by "-" and a number.
BOSS_BOARD = "boss_fight"                 # the number is a boss stage
MINESWEEPER_BOARD = "minesweeper"         # the number is a difficulty tier
BRUTE_FORCE_BOARD = "new_infinite_score"  # the number is a difficulty tier
CORE_AREA_BOARD = multiverse.RANK_NAME        # the number is a rotation; the name comes from the Core Area data

# The rank the game gets for a player who is not on the board.
UNRANKED = -1
# The floor number Brute Force rows carry; the game only shows this field on the Minesweeper board.
BRUTE_FORCE_FLOOR = 4
# The name shown for the viewer's own row before login.
NAMELESS = "Wanderer"
# The score multiplier of a run that has none saved.
NO_BONUS = 1.0
# The refresh time of an answer that is not a real board: none.
NO_REFRESH = 0


# One player's result on a board, before ranks are given.
class Row(NamedTuple):
    sort_key: tuple          # the smallest ranks first; ends with the player id so ties keep one order
    account: str             # whose result it is
    value: int               # the number the board shows: a time, a star count or a score
    fight_time: int          # the run's fight time in seconds, 0 where a board has none
    coefficient: float       # the run's score multiplier
    squad: list              # the characters shown with the result


# One character as boards show it.
def _member(position: int, character: int, power: int, outfit: int) -> dict:
    return {"pos": position, "buddy_id": character, "power": power, "fashion": outfit}


# The boss board of one boss (`base_id`): shortest clear time first, with the squad saved with that time.
def boss_rows(profiles: dict, base_id: int) -> list:
    rows, key = [], str(base_id)
    for account, profile in profiles.items():
        seconds = (profile.get("boss_fight_pass_times") or {}).get(key)
        if seconds is None or int(seconds) < 0:    # a negative time marks a stage that does not count
            continue
        squad = ((profile.get("boss_fight_squads") or {}).get(key)) or []
        members = [_member(potential_toggle.pack_pos(m.get("pos", slot), m.get("pot")), int(m.get("buddy_id", 0)),
                           int(m.get("power", 0)), int(m.get("fashion", 0))) for slot, m in enumerate(squad, 1)]
        rows.append(Row((int(seconds), directory.uuid_of(account)), account, int(seconds), int(seconds), NO_BONUS, members))
    return rows


# The Core Area board of one rotation: most stars first, then players who beat both bosses, by total boss time.
# Characters are shown as they are now, not as they were in the run.
def core_area_rows(profiles: dict, rotation: int) -> list:
    rows = []
    for account, profile in profiles.items():
        entry = multiverse.board_entry(profile, rotation)
        if entry["stars"] <= 0:
            continue
        members = []
        for slot, member in enumerate(entry["squad"], 1):
            now = cards.character_snapshot(profile, member["buddy_id"], account)
            position = potential_toggle.pack_pos(slot, member["pot"])
            members.append(_member(position, member["buddy_id"], now["power"], now["fashion"]))
        boss_time = entry["boss_time"]
        key = (-entry["stars"], 0 if boss_time else 1, boss_time or 0, directory.uuid_of(account))
        rows.append(Row(key, account, entry["stars"], boss_time or 0, NO_BONUS, members))
    return rows


# A saved Minesweeper tier record of one account, empty if never played.
def _minesweeper_tier(profile: dict, tier: int) -> dict:
    return ((profile.get("minesweeper") or {}).get("tiers") or {}).get(str(tier)) or {}


# The Minesweeper board of one tier: highest best score first.
def minesweeper_rows(profiles: dict, tier: int) -> list:
    rows = []
    for account, profile in profiles.items():
        score = int(_minesweeper_tier(profile, tier).get("history", 0) or 0)
        if score > 0:
            rows.append(Row((-score, directory.uuid_of(account)), account, score, 0, NO_BONUS, []))
    return rows


# The Brute Force board of one tier: highest score first, then the shorter fight.
# A score saved without a squad has none to show here; the viewer's own row gets their current one when it is served.
def brute_force_rows(profiles: dict, tier: int) -> list:
    rows = []
    for account, profile in profiles.items():
        record = (profile.get("infinite_scores") or {}).get(str(tier)) or {}
        score = int(record.get("score", 0) or 0)
        if score <= 0:
            continue
        members = [dict(m, pos=potential_toggle.pack_pos(m.get("pos", 0), m.get("pot"))) for m in (record.get("buddys") or [])]
        fight_time = int(record.get("fight_time", 0) or 0)
        coefficient = float(record.get("coeff", NO_BONUS) or NO_BONUS)
        rows.append(Row((-score, fight_time, directory.uuid_of(account)), account, score, fight_time, coefficient, members))
    return rows


# How a player appears on a row.
def _player(account: str, profile: dict) -> dict:
    return {"uuid": directory.uuid_of(account), "name": directory.display_name(account, profile),
            "face_id": int(profile.get("face_id") or directory.DEFAULT_AVATAR), "grade": seer.level_in_profile(profile)}


# The viewer's own row when they are not on the board.
def _unranked(me: str, my_uuid: int) -> dict:
    profile = state_store.load_profile(me) if me else {}
    player = {"uuid": my_uuid, "name": directory.display_name(me) if me else NAMELESS,
              "face_id": int(profile.get("face_id") or directory.DEFAULT_AVATAR), "grade": seer.level_in_profile(profile)}
    return {"rank": UNRANKED, "value": 0, "snapinfo": player,
            "infinite_data": {"fight_time": 0, "buddy_list": [], "coeff": NO_BONUS}, "floor_idx": 0}


# The floor number a ranked row carries on this kind of board.
def _floor(board: str, profile: dict, number: int) -> int:
    if board == BRUTE_FORCE_BOARD:
        return BRUTE_FORCE_FLOOR
    if board == MINESWEEPER_BOARD:
        return int(_minesweeper_tier(profile, number).get("best_floor", 0) or 0)
    return 0


# The rows of a board, or None for a board or number that does not exist.
# `boss_points` maps a boss stage to its boss.
def _rows(board: str, number: int, profiles: dict, boss_points: dict) -> Optional[list]:
    if board == BOSS_BOARD:
        boss = boss_points.get(number)
        return boss_rows(profiles, boss["base_id"]) if boss else None
    if board == CORE_AREA_BOARD:
        return core_area_rows(profiles, number) if 1 <= number <= multiverse.CYCLES else None
    if board == MINESWEEPER_BOARD:
        return minesweeper_rows(profiles, number)
    if board == BRUTE_FORCE_BOARD:
        return brute_force_rows(profiles, number)
    return None


# Whether the board `board` with this `number` exists, which is cheap to know before any account is read.
def _exists(board: str, number: int, boss_points: dict) -> bool:
    if board == BOSS_BOARD:
        return number in boss_points
    if board == CORE_AREA_BOARD:
        return 1 <= number <= multiverse.CYCLES
    return board in (MINESWEEPER_BOARD, BRUTE_FORCE_BOARD)


# The board `name` built from every account's saved results, the same for every viewer.
# It holds its ranked entries, and each entry by account.
# The squad is only read for the viewer, so none is read here.
def _build_board(board: str, number: int, boss_points: dict) -> dict:
    profiles = {account: state_store.load_profile(account) for account in directory.all_accounts()}
    rows = _rows(board, number, profiles, boss_points)
    entries, by_account = [], {}
    for rank, row in enumerate(sorted(rows or [], key=lambda r: r.sort_key), 1):
        profile = profiles[row.account]
        entry = {"rank": rank, "value": row.value, "snapinfo": _player(row.account, profile),
                 "infinite_data": {"fight_time": row.fight_time, "buddy_list": row.squad, "coeff": row.coefficient},
                 "floor_idx": _floor(board, profile, number)}
        entries.append(entry)
        by_account[row.account] = entry
    return {"entries": entries, "by_account": by_account}


# The viewer's own entry on a Brute Force board: a score saved without a squad shows their current one.
def _with_live_squad(entry: dict, live_squad: Callable) -> dict:
    if entry["infinite_data"]["buddy_list"]:
        return entry
    members = [_member(m.get("pos", 0), m.get("buddy_id", 0), m.get("power", 0), m.get("fashion", 0)) for m in live_squad()]
    return dict(entry, infinite_data=dict(entry["infinite_data"], buddy_list=members))


# The boards, kept for REFRESH_SECONDS each.
BOARDS = cache.BoardCache()


# The answer for the board `name` ("<board>-<number>") as the viewer `me` sees it. An unknown board answers empty.
# The board is built at most once per refresh period and shared; only the viewer's own row is worked out per request.
# (Every request used to read every account file and rank them again.)
def board_answer(name: str, me: str, my_uuid: int, boss_points: dict, live_squad: Callable, now: Optional[int] = None) -> dict:
    board, _dash, number_text = name.rpartition("-")
    mine = _unranked(me, my_uuid)
    empty = {"rank_name": name, "rank_list": [], "my_rank": mine, "total_rank": 0, "refresh_time": NO_REFRESH}
    try:
        number = int(number_text)
    except (TypeError, ValueError):
        return {"errcode": 0, "rank_list": empty}
    if not _exists(board, number, boss_points):
        return {"errcode": 0, "rank_list": empty}
    now = int(clock.time()) if now is None else now
    built = BOARDS.get(name, now, lambda: _build_board(board, number, boss_points))
    entries, my_entry = built["entries"], built["by_account"].get(me)
    if my_entry is not None and board == BRUTE_FORCE_BOARD:
        patched = _with_live_squad(my_entry, live_squad)
        if patched is not my_entry:
            entries = [patched if entry is my_entry else entry for entry in entries]
            my_entry = patched
    ranking = {"rank_name": name, "rank_list": entries, "my_rank": dict(my_entry) if my_entry else dict(mine),
               "total_rank": len(entries), "refresh_time": cache.next_refresh(now)}
    return {"errcode": 0, "rank_list": ranking}
