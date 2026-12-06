# The cards the game shows for characters, weapons and battle squads.

from typing import Callable, NamedTuple, Optional

from features.roster import combat_power
from features.roster import potential_toggle
from features.roster import skill_levels
import state_store
from features.ancient_marks import board
from features.assist import data as assist_data
from features.roster import data
from features.wardrobe import rules as wardrobe_rules

# The highest talent level.
MAX_TALENT = 5


# How a battle squad card looks up what the roster does not hold.
class SquadLookups(NamedTuple):
    support_row: Callable   # (owner, character, row type, index) -> a friend's support character, or None
    log: Callable           # writes a log line


# A character's talent level: the saved one, or one below their breakthrough level (up to 5) if that is higher.
def talent_level(progress: dict) -> int:
    return max(progress["talent_lv"], min(MAX_TALENT, max(0, progress["break_lv"] - 1)))


# A character's combat power, from their levels, skills, equipped weapon and Ancient Marks.
def combat_score(account_id: str, row: dict) -> int:
    character = row["id"]
    progress = state_store.get_buddy_progress(account_id, character)
    equipped = state_store.get_equipped_instance_id(account_id, character)
    weapon = state_store.get_instance(account_id, equipped) if equipped else None
    skills = [state_store.get_skill_progress(account_id, character, skill)["lv"] for skill in row["skills"]]
    marks = board.build_graph(character, state_store.get_puzzles(account_id))["puzzle_place_infos"]
    return combat_power.calc_buddy_final_score(
        character, progress["lv"], progress["break_lv"], progress["advance"], skills,
        weapon["weapon_id"] if weapon else None, weapon["break_lv"] if weapon else 1, talent_level(progress), marks,
        weapon["lv"] if weapon else 1, weapon.get("advance", 1) if weapon else 1)


# The combat power, or 0 for no account, an unknown character or a failed calculation.
def combat_power_of(account_id: str, character: int, log: Callable) -> int:
    if not account_id:
        return 0
    row = data.CATALOG.get(character)
    if not row:
        return 0
    try:
        return combat_score(account_id, row)
    except Exception as error:
        log(f"[gate] _buddy_combat_power failed for buddy_id={character}: {error}")
        return 0


# The skills on a character's card. Switched-on potentials add bonus levels, up to each skill's highest level.
def _skills(account_id: str, row: dict, advance: int) -> list:
    entries = []
    for skill in row["skills"]:
        level = state_store.get_skill_progress(account_id, row["id"], skill)["lv"]
        bonus = skill_levels.virtual_level_for_advance(advance) - 1
        entries.append({"id": skill, "lv": min(level + bonus, data.SKILL_MAX_LEVELS.get(skill, level)),
                        "virtual_level": level})
    return entries


# The Profile Story entries unlocked at a bond level, each marked as read or not. "ADD" entries are always listed.
def _stories(account_id: str, character: int, bond_level: int) -> list:
    read = set(state_store.get_buddy_archive_read_ids(account_id))
    return [{"archive_id": entry["archive_id"], "state": 1 if entry["archive_id"] in read else 0}
            for entry in data.STORIES.get(character, [])
            if entry["event"] == "ADD" or bond_level >= entry.get("favor_lv", 0)]


# A character as the game receives them, or None for an unknown one. Takes the account, so a friend's works too.
def character_card(account_id: str, character: int, log: Callable) -> Optional[dict]:
    row = data.CATALOG.get(character)
    if not row:
        return None
    progress = state_store.get_buddy_progress(account_id, character)
    equipped = state_store.get_equipped_instance_id(account_id, character)
    switched_on = potential_toggle.effective_advance(account_id, character, progress["advance"])
    try:
        power = combat_score(account_id, row)
    except Exception as error:
        log(f"[gate] combat_power calc failed for buddy_id={character}: {error}")
        power = 0
    bond = state_store.get_buddy_favor(account_id, character)
    return {
        "id": row["id"], "uuid": row["buddy_uuid"], "lv": progress["lv"], "break_lv": progress["break_lv"],
        "advance": progress["advance"], "fashion": wardrobe_rules.worn_outfit(account_id, data.CATALOG, character),
        "exp": progress["exp"], "weapon": equipped or 0, "lSkill": _skills(account_id, row, switched_on),
        "lNewAdvance": [], "lAdvanceSkill": [], "follow_time": 0,
        "lArchives": _stories(account_id, character, bond["favor_lv"]), "firstclick": True, "power": power,
        "favor_lv": bond["favor_lv"], "favor_exp": bond["favor_exp"], "favor_already_exp": 0,
        "talent_lv": talent_level(progress), "favor_item_already_exp": bond["favor_item_already_exp"],
        "puzzle_graph": board.build_graph(character, state_store.get_puzzles(account_id)),
        "gained_favor_award_level": bond["gained_favor_award_level"], "last_reset_break_lv": 1,
    }


# A weapon as the game receives it. Its owner is shown only while it is equipped; `now` dates undated ones.
def weapon_card(account_id: str, uuid: int, weapon: dict, now: int) -> dict:
    character = weapon["buddy_id"]
    equipped = state_store.get_equipped_instance_id(account_id, character)
    return {"id": weapon["weapon_id"], "uuid": uuid, "lv": weapon["lv"], "break_lv": weapon["break_lv"],
            "exp": weapon["exp"], "lock": 1 if weapon["locked"] else 0, "advance": weapon["advance"],
            "owner": character if uuid == equipped else 0, "create_time": weapon.get("create_time", now),
            "gemstone_slot": []}


# The support row of a borrowed squad member, or None if they are not the friend's character picked.
def _borrowed_row(account_id: str, character: int, lookups: SquadLookups) -> Optional[dict]:
    pick = (state_store.load_profile(account_id).get("assist_pick") or {}) if account_id else {}
    if not pick.get("owner") or int(pick.get("buddy_id") or 0) != int(character):
        return None
    return lookups.support_row(pick["owner"], character, assist_data.FRIEND_ROW, 0)


# One squad member's entry. `levels` holds their power, level, breakthrough level and outfit.
def _squad_member(position: int, character: int, borrowed: bool, main: bool, levels: dict) -> dict:
    return {"pos": position, "buddy_id": character, "power": levels["power"], "status": 1 if borrowed else 0,
            "is_main": main, "lv": levels["lv"], "break_lv": levels["break_lv"], "fashion": levels["fashion"]}


# An own squad member's power, level, breakthrough level and outfit.
def _own_levels(account_id: str, character: int, log: Callable) -> dict:
    progress = state_store.get_buddy_progress(account_id, character) if account_id else None
    return {"power": combat_power_of(account_id, character, log),
            "lv": progress["lv"] if progress else 0, "break_lv": progress["break_lv"] if progress else 0,
            "fashion": wardrobe_rules.worn_outfit(account_id, data.CATALOG, character)}


# A squad as the battle screens show it. If no member is in the main position, the first one is shown as main.
# A borrowed member is shown with the levels their owner lends them at.
def battle_squad(account_id: str, team: Optional[dict], lookups: SquadLookups) -> list:
    team = team or {}
    main = team.get("main_pos")
    shown = []
    for member in team.get("buddys") or []:
        position, character = member.get("pos", 0), member.get("buddy_id", 0)
        borrowed = member.get("buddy_type") == assist_data.BORROWED_MEMBER
        levels = (_borrowed_row(account_id, character, lookups) if borrowed
                  else _own_levels(account_id, character, lookups.log))
        if levels:
            shown.append(_squad_member(position, character, borrowed, position == main, levels))
    if shown and not any(member["is_main"] for member in shown):
        shown[0]["is_main"] = True
    return shown
