# The profile card other players see: name, level, characters, scores, ranks and the character on the hub screen.

from typing import Callable, Optional

import account_store
import clock
from features.wardrobe import outfits
from features.seer_level import seer
import state_store
from core import directory
from features.friends import relations
from features.achievements import rules as achievements

# Support character slots on a card.
SUPPORT_SLOTS = 3
# Where the hub screen character stands (x, y, size) until the player moves it.
DEFAULT_HUB_POSITION = (387.0, -14.0, 1.0)
# The character on the hub screen of an account that has not chosen one (the first story character).
DEFAULT_HUB_CHARACTER = 1001001
# A character's default outfit id is this plus the character id, in the game's outfit table.
DEFAULT_OUTFIT_BASE = 2000000
# Seconds a calculated character power is reused, because calculating it reads the whole character.
POWER_CACHE_SECONDS = 30
# Seconds the rank positions are reused, because they sort every account.
RANK_CACHE_SECONDS = 5

# How a card finds a worn outfit and a character's power.
# The Friends gate sets them when a connection is set up, so power shows on cards and leaderboards from the start.
_resolvers = {"outfit": None, "power": None}
# {(account, character id): (time calculated, power)}
_power_cache: dict = {}
# The last rank tables: {"t": when, "infinite": {tier: {account: rank}}, "boss": {boss: {account: rank}}}
_rank_cache: dict = {"t": 0.0, "infinite": {}, "boss": {}}


# Sets how cards find a worn outfit, `outfit(profile, character)`, and a power, `power(account, character)`.
def use_resolvers(outfit: Callable, power: Callable) -> None:
    _resolvers.update(outfit=outfit, power=power)


# Positions starting at 1 from [((sort key...), account)]: the smallest key ranks first.
def _positions(entries: list) -> dict:
    return {account: position for position, (_key, account) in enumerate(sorted(entries), 1)}


# Every account's rank in each endless mode tier and Echoes boss, from the score summaries in the account index.
# A higher score ranks first, then a shorter fight; for bosses a shorter time.
def _rank_tables() -> dict:
    now = clock.time()
    if now - _rank_cache["t"] < RANK_CACHE_SECONDS:
        return _rank_cache
    store = account_store.get_store()
    endless, bosses = {}, {}
    for account in directory.all_accounts():
        scores = (store.volatile.get(account) or {}).get("scores") or {}
        for tier, record in (scores.get("infinite") or {}).items():
            score = int((record or {}).get("score", 0) or 0)
            if score > 0:
                key = (-score, int((record or {}).get("fight_time", 0) or 0), directory.uuid_of(account))
                endless.setdefault(tier, []).append((key, account))
        for boss, best_time in (scores.get("boss") or {}).items():
            if best_time is not None and int(best_time) >= 0:
                bosses.setdefault(boss, []).append(((int(best_time), directory.uuid_of(account)), account))
    _rank_cache["infinite"] = {tier: _positions(entries) for tier, entries in endless.items()}
    _rank_cache["boss"] = {boss: _positions(entries) for boss, entries in bosses.items()}
    _rank_cache["t"] = now
    return _rank_cache


# How many different weapons the account owns; 0 if they cannot be read.
def _weapon_count(account_id: str) -> int:
    try:
        weapons = state_store.list_instances(account_id).values()
        return len({int(weapon.get("weapon_id", 0)) for weapon in weapons if weapon.get("weapon_id")})
    except Exception:
        return 0


# How many achievements the account has completed; 0 if they cannot be read.
def _achievement_count(account_id: str) -> int:
    try:
        done = achievements.load(account_id)["done"]
        return sum(1 for achievement in achievements.ACHS.values() if str(achievement["task"]) in done)
    except Exception:
        return 0


# A character's combat power, or 0 when it cannot be worked out.
def _power(account_id, character_id: int) -> int:
    resolve = _resolvers["power"]
    if resolve is None or account_id is None:
        return 0
    key = (account_id, int(character_id))
    cached = _power_cache.get(key)
    if cached and clock.time() - cached[0] < POWER_CACHE_SECONDS:
        return cached[1]
    try:
        value = int(resolve(account_id, int(character_id)) or 0)
    except Exception:
        value = 0
    _power_cache[key] = (clock.time(), value)
    return value


# The outfit the account has on a character, or 0.
def _outfit(profile: dict, character_id: int) -> int:
    resolve = _resolvers["outfit"]
    if resolve is not None:
        try:
            outfit_id = int(resolve(profile, character_id) or 0)
            if outfit_id:
                return outfit_id
        except Exception:
            pass
    return int((profile.get("worn_fashions") or {}).get(str(character_id)) or 0)


# The outfit worn on a character per the game's character table `catalog`; 0 for a character not in it.
def worn_outfit(catalog: dict, profile: dict, character_id: int) -> int:
    row = catalog.get(int(character_id))
    if not row:
        return 0
    return outfits.worn_buddy_outfit(profile, row)


# One character as a card shows it. Without an account its power shows as 0.
def character_snapshot(profile: dict, character_id: int, account_id=None) -> dict:
    progress = (profile.get("buddy_progress") or {}).get(str(character_id)) or {}
    return {"id": int(character_id), "lv": int(progress.get("lv", 1)), "break_lv": int(progress.get("break_lv", 1)),
            "advance": int(progress.get("advance", 1)), "fashion": _outfit(profile, character_id),
            "power": _power(account_id, character_id)}


# An empty support slot.
def _empty_snapshot() -> dict:
    return {"id": 0, "lv": 0, "break_lv": 0, "advance": 0, "fashion": 0, "power": 0}


# The card's characters: the three support slots, then all owned characters or only the chosen ones.
def _characters(profile: dict, account_id: Optional[str] = None) -> dict:
    owned = set(int(character) for character in (profile.get("buddy_progress") or {}).keys())
    slots = list(profile.get("assist_buddy_list") or [])[:SUPPORT_SLOTS]
    support = [character_snapshot(profile, c, account_id) if c and int(c) in owned else _empty_snapshot() for c in slots]
    support += [_empty_snapshot() for _ in range(SUPPORT_SLOTS - len(support))]
    show_all = profile.get("show_all_buddy", True)
    shown = sorted(owned) if show_all else [int(c) for c in (profile.get("appoint_buddy_list") or []) if int(c) in owned]
    return {"assist_buddys": support, "appoint_buddys": [character_snapshot(profile, c, account_id) for c in shown],
            "show_all_buddy": bool(show_all), "all_buddy_num": len(owned)}


# The character on the hub screen: which one, its outfit and position, and the records the player pinned.
def _hub_character(profile: dict) -> dict:
    saved = profile.get("buddy_spine") or {}
    character = int(saved.get("buddy_id") or profile.get("board_id") or DEFAULT_HUB_CHARACTER)
    outfit_id = int(saved.get("fashion_id") or 0) or _outfit(profile, character) or (DEFAULT_OUTFIT_BASE + character)
    result = {"buddy_id": character,
              "fashion_id": outfit_id,
              "px": float(saved["px"]) if saved.get("px") is not None else DEFAULT_HUB_POSITION[0],
              "py": float(saved["py"]) if saved.get("py") is not None else DEFAULT_HUB_POSITION[1],
              "scale": float(saved["scale"]) if saved.get("scale") else DEFAULT_HUB_POSITION[2],
              "is_break": bool(saved.get("is_break"))}
    for key in ("boss_fight_id", "infiniter_id"):    # the Echoes boss and endless tier shown on the card, if picked
        if saved.get(key):
            result[key] = int(saved[key])
    return result


# The endless mode part of a card: each tier's score and rank. Tiers with unreadable data are left out.
def _endless_records(profile: dict, account_id: str, ranks: dict) -> list:
    records = []
    for tier, record in (profile.get("infinite_scores") or {}).items():
        try:
            records.append({"id": int(tier), "rank": int(ranks["infinite"].get(tier, {}).get(account_id, 0)),
                            "score": int((record or {}).get("score", 0))})
        except (TypeError, ValueError):
            continue
    return records


# What every card shows, whoever looks at it.
def _card(account_id: str, profile: dict) -> dict:
    ranks = _rank_tables()
    endless = _endless_records(profile, account_id, ranks)
    bosses = [{"id": int(boss), "rank": int(ranks["boss"].get(boss, {}).get(account_id, 0)), "time": int(best_time)}
              for boss, best_time in (profile.get("boss_fight_pass_times") or {}).items()
              if best_time is not None and int(best_time) > 0]
    return {
        "uuid": directory.uuid_of(account_id), "icon": int(profile.get("face_id") or directory.DEFAULT_AVATAR),
        "lv": seer.level_in_profile(profile),
        "name": directory.display_name(account_id, profile),
        "offline_time": directory.offline_time(account_id, profile),
        "quotation": str(profile.get("quotation") or ""), "buddy_show_info": _characters(profile, account_id),
        "birthday": [int(profile.get("birth_month") or 0), int(profile.get("birth_day") or 0)],
        "title": int(profile.get("worn_title") or 0), "active_titles": [],
        "guild_name": "", "guild_position": 0, "achievement_num": _achievement_count(account_id),    # no guilds exist
        "bussiness_card": int(profile.get("using_card") or 0), "equip_num": _weapon_count(account_id),    # game's spelling
        "infinte_data": endless, "boss_fight_data": bosses, "week_pvp_data": [],    # weekly PvP does not exist
        "buddy_spine_info": _hub_character(profile),
    }


# A friend's card, with this player's note about them.
def friend_card(my_profile: dict, account_id: str, profile: dict) -> dict:
    card = _card(account_id, profile)
    card["note"] = str((my_profile.get("friend_notes") or {}).get(str(directory.uuid_of(account_id)), ""))
    card["friend_num"] = len(profile.get("friend_list") or {})
    card["friend_num_limit"] = relations.FRIEND_LIMIT
    return card


# Any player's card, with how they stand to this player; `asked_at` is when they asked to be friends.
def player_card(my_profile: dict, account_id: str, profile: dict, asked_at: int = 0) -> dict:
    card = _card(account_id, profile)
    uuid = directory.uuid_of(account_id)
    if str(uuid) in (my_profile.get("friend_list") or {}):
        status = relations.FRIEND
    elif uuid in (my_profile.get("friend_apply_out") or []):
        status = relations.APPLIED
    else:
        status = relations.APPLY
    card["friend_num"] = len(profile.get("friend_list") or {})
    card["friend_num_limit"] = relations.FRIEND_LIMIT
    card["friend_status"] = status
    card["apply_time"] = int(asked_at)
    return card


# A friend's character sheet. `build(account, character)` is the server's full character data.
# None when they do not own the character or it has no weapon, which the game's sheet requires.
def character_sheet(account_id: str, character_id: int, build: Callable) -> Optional[dict]:
    if not account_id or not state_store.is_buddy_owned(account_id, character_id):
        return None
    character = build(account_id, character_id)
    if not character:
        return None
    weapon_uuid = character.get("weapon")
    weapon = state_store.get_instance(account_id, weapon_uuid) if weapon_uuid else None
    if not weapon:
        return None
    sheet = {key: character[key] for key in ("id", "lv", "break_lv", "advance", "fashion", "exp")}
    sheet["weapon_info"] = {"id": weapon["weapon_id"], "lv": weapon["lv"], "break_lv": weapon["break_lv"],
                            "exp": int(weapon.get("exp", 0) or 0), "advance": int(weapon.get("advance", 1) or 1),
                            "gemstone_list": []}
    sheet.update({key: character[key] for key in ("lSkill", "favor_lv", "favor_exp", "talent_lv", "puzzle_graph")})
    sheet.update(lAdvanceSkill=[], refine_lv=0, relic_data=[], relic_slot=[])    # relics and refine are not kept
    return sheet


# A character's combat power for a card, or 0 if the account does not own it. `build` as above.
def power_of(account_id: str, character_id: int, build: Callable) -> int:
    if not account_id or not state_store.is_buddy_owned(account_id, character_id):
        return 0
    character = build(account_id, character_id)
    return int(character.get("power", 0)) if character else 0
