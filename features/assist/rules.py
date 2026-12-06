# Which support characters are offered, picking one, and the Mutual Aid Points a borrowed character's owner earns.

from typing import Callable, NamedTuple, Optional

import clock
from features.roster import combat_power
from features.seer_level import seer
import state_store
from core import daily_reset, directory
from features.achievements import rules as achievement_rules
from features.assist import data, limits
from features.player_card import rules as player_card_rules


# What building a support row needs from the rest of the server.
class RowLookups(NamedTuple):
    build_character: Callable    # (account, character) -> the character as its owner's own game shows it
    catalog: dict                # the character table by id, for each character's skills
    skill_max: dict              # skill id -> its highest level
    advance_bonus: Callable      # (advance) -> the level its skills count as, 1 meaning no bonus
    seer_level: Callable         # () -> the borrower's Seer level, which limits the borrowed character
    log: Callable                # writes a line to the server log


# Today's day number, by the daily reset.
def today() -> int:
    return daily_reset.day_index(int(clock.time()))


# How many characters an account borrowed today (or with `key` "assist_used", how often its own were borrowed).
def uses_today(account_id: str, key: str = "assist_uses") -> int:
    return state_store.assist_uses_today(account_id, today(), key)


# The ids of an account's friends, as text.
def _friend_ids(account_id: str) -> set:
    profile = state_store.load_profile(account_id) if account_id else {}
    return {str(friend) for friend in (profile.get("friend_list") or {})}


# One of `owner`'s characters as the support screen shows it, or None for an unknown character.
# Levels are lowered to the borrower's limits; if the power cannot be computed, the owner's own power is shown.
def support_row(lookups: RowLookups, owner: str, character: int, row_type: int, index: int) -> Optional[dict]:
    built = lookups.build_character(owner, character)
    profile = state_store.load_profile(owner)
    if not built:
        return None
    lowered = limits.owner_build(owner, character, lookups.seer_level())
    equip = lowered["equip"] or {}
    skill_ids = lookups.catalog[int(character)]["skills"]
    levels = [min(state_store.get_skill_progress(owner, character, skill)["lv"],
                  limits.skill_level_cap(skill, lowered["break_lv"])) for skill in skill_ids]
    bonus = lookups.advance_bonus(lowered["advance"]) - 1
    skills = [{"id": skill, "lv": min(level + bonus, lookups.skill_max.get(skill, level)), "virtual_level": level}
              for skill, level in zip(skill_ids, levels)]
    try:
        power = combat_power.calc_buddy_final_score(
            int(character), lowered["lv"], lowered["break_lv"], lowered["advance"], levels, equip.get("id"),
            equip.get("break_lv", 1), lowered["talent_lv"],
            built["puzzle_graph"]["puzzle_place_infos"] if built.get("puzzle_graph") else [], equip.get("lv", 1),
            equip.get("advance", 1))
    except Exception as error:
        lookups.log(f"[gate] assist power calc failed for buddy_id={character}: {error}")
        power = built["power"]
    owner_uuid = directory.uuid_of(owner)
    snapshot = {"uuid": owner_uuid, "name": directory.display_name(owner, profile),
                "face_id": int(profile.get("face_id") or directory.DEFAULT_AVATAR),
                "grade": seer.level_in_profile(profile)}
    return {"uuid": owner_uuid, "id": int(character), "type": row_type, "lv": lowered["lv"],
            "break_lv": lowered["break_lv"], "advance_lv": lowered["advance"],
            "weapon_id": int(equip.get("id") or 0), "weapon_lv": int(equip.get("lv") or 1),
            "weapon_advance_lv": int(equip.get("advance") or 1), "weapon_break_lv": int(equip.get("break_lv") or 1),
            "snap_info": snapshot, "fashion": built["fashion"], "skill": skills, "talent_lv": lowered["talent_lv"],
            "relic_data": [], "relic_slot": [], "gemstone_list": [], "power": power, "index": index,
            "equip_fashion": 0, "puzzle_graph": built["puzzle_graph"]}


# The (account, character) support slots of the borrower's friends, mixed in an order `seed` changes.
# Only owned characters set as support characters count; accounts that are not friends offer none.
def _candidates(account_id: str, seed: int) -> list:
    friends = _friend_ids(account_id)
    ordered = []
    for owner in directory.all_accounts():
        if owner == account_id:
            continue
        profile = state_store.load_profile(owner)
        owned = {int(character) for character in (profile.get("buddy_progress") or {})}
        for slot, character in enumerate(list(profile.get("assist_buddy_list") or [])[:player_card_rules.ASSIST_SLOT_COUNT], 1):
            if (character and int(character) in owned and data.CHARACTER_ELEMENT.get(int(character)) in data.ELEMENTS
                    and str(directory.uuid_of(owner)) in friends):
                ordered.append((hash((seed, owner, character)) & 0xffff, owner, int(character), slot))
    ordered.sort()
    return [(owner, character) for _mix, owner, character, _slot in ordered]


# {element: support rows} for the support screen. Each row's index numbers the rows of all elements from 1.
def pool(lookups: RowLookups, account_id: str, seed: int) -> dict:
    offered = {int(element): [] for element in data.ELEMENTS}
    listed: set = set()    # (owner, character) of the rows made, whose count numbers the next row
    for owner, character in _candidates(account_id, seed):
        rows = offered[data.CHARACTER_ELEMENT[character]]
        friend_rows = sum(1 for row in rows if row["type"] == data.FRIEND_ROW)
        if len(rows) >= data.PER_ELEMENT or friend_rows >= data.FRIENDS_PER_ELEMENT:
            continue
        row = support_row(lookups, owner, character, data.FRIEND_ROW, len(listed) + 1)
        if row:
            listed.add((owner, character))
            rows.append(row)
    return offered


# Saves the support character picked for a stage, if the row is still offered, the stage allows one and borrows are left.
# `wanted` is the game's request. Returns (saved, the row found or None, its owner or None).
def pick(lookups: RowLookups, account_id: str, seed: int, wanted: dict) -> tuple[bool, Optional[dict], Optional[str]]:
    stage, slot = int(wanted.get("episode_id") or 0), int(wanted.get("pos") or 0)
    rows = pool(lookups, account_id, seed).get(int(wanted.get("element_id") or 0), [])
    row = next((row for row in rows if row["index"] == int(wanted.get("index") or 0)), None)
    owner = directory.account_by_uuid(row["uuid"]) if row else None
    used = uses_today(account_id)
    if not (row and owner and stage in data.SUPPORT_STAGES and slot > 0 and used < data.DAILY_BORROWS):
        return False, row, owner
    state_store.update_profile(account_id, assist_pick={
        "point_id": stage, "pos": slot, "owner": str(owner), "buddy_id": int(row["id"])})
    return True, row, owner


# What counting a borrow gave: who owns the character, which it is and the day's totals.
class Borrow(NamedTuple):
    owner: str        # the account that lent the character
    character: int    # the borrowed character's id, as saved with the pick
    uses: int         # the borrower's borrows today
    lent: int         # times the owner's characters were borrowed today
    points: int       # Mutual Aid Points the owner earned for this borrow, 0 at the daily limit


# Counts a borrow when a fight starts with the picked character in the team, and credits its owner. None otherwise.
def count_borrow(account_id: str, team: dict) -> Optional[Borrow]:
    members = (team or {}).get("buddys") or []
    if not account_id or not any(member.get("buddy_type") == data.BORROWED_MEMBER for member in members):
        return None
    picked = state_store.load_profile(account_id).get("assist_pick") or {}
    owner = picked.get("owner")
    if not owner or not any(member.get("buddy_type") == data.BORROWED_MEMBER
                            and int(member.get("buddy_id") or 0) == int(picked.get("buddy_id") or -1)
                            for member in members):
        return None
    uses = state_store.assist_uses_add(account_id, today())
    lent = state_store.assist_uses_add(owner, today(), "assist_used")
    achievement_rules.bump(owner, "assist_borrowed")
    friend = str(directory.uuid_of(owner)) in _friend_ids(account_id)
    points = state_store.assist_points_credit(owner, today(), data.FRIEND_AWARD if friend else data.STRANGER_AWARD,
                                              data.DAILY_POINT_LIMIT)
    return Borrow(owner, picked.get("buddy_id"), uses, lent, points)


# Points earned on earlier days that are now due, marked as paid. Returns (points due, points paid for yesterday).
def settle(account_id: str) -> tuple[int, int]:
    return state_store.assist_points_settle(account_id, today())
