# Lowers a borrowed support character to what the borrower's Seer level allows. Both servers use this.

import state_store
from features.assist import data


# The limits for a borrower of this Seer level: the highest band it has reached.
def band(seer_level: int) -> dict:
    seer_level = int(seer_level or 1)
    reached = data.LEVEL_BANDS[0]
    for row in data.LEVEL_BANDS:
        if row["min_level"] <= seer_level:
            reached = row
    return reached


# The talent level a breakthrough gives.
def talent_for_break(break_lv: int) -> int:
    return min(data.TOP_TALENT_LEVEL, max(0, int(break_lv) - 1))


# The highest level a skill may have at a breakthrough. Level 1 needs nothing; levels are checked in order.
def skill_level_cap(skill_id: int, break_lv: int) -> int:
    needed = data.SKILL_BREAKTHROUGHS.get(int(skill_id)) or []
    level = 1
    for next_level in range(2, len(needed) + 1):
        if needed[next_level - 1] > int(break_lv):
            break
        level = next_level
    return level


# A character's and weapon's levels after the borrower's limits; talent cannot exceed what the lowered breakthrough gives.
def capped(seer_level: int, lv: int, break_lv: int, equip_lv: int, equip_break: int, talent_lv: int) -> dict:
    row = band(seer_level)
    break_lv = min(int(break_lv), row["buddy_break"])
    return {"lv": min(int(lv), row["buddy_level"]), "break_lv": break_lv,
            "weapon_lv": min(int(equip_lv), row["equip_level"]),
            "weapon_break_lv": min(int(equip_break), row["equip_break"]),
            "talent_lv": min(int(talent_lv), talent_for_break(break_lv))}


# The owner's character as the borrower gets it: its saved progress and weapon after the limits. Advance is not limited.
def owner_build(owner: str, character: int, seer_level: int) -> dict:
    progress = state_store.get_buddy_progress(owner, character)
    instance_id = state_store.get_equipped_instance_id(owner, character)
    weapon = state_store.get_instance(owner, instance_id) if instance_id is not None else None
    talent = max(progress["talent_lv"], talent_for_break(progress["break_lv"]))
    levels = capped(seer_level, progress["lv"], progress["break_lv"], weapon["lv"] if weapon else 1,
                    weapon["break_lv"] if weapon else 1, talent)
    equip = ({"id": weapon["weapon_id"], "lv": levels["weapon_lv"], "break_lv": levels["weapon_break_lv"],
              "advance": weapon.get("advance", 1)} if weapon else None)
    return {"lv": levels["lv"], "break_lv": levels["break_lv"], "advance": progress["advance"],
            "talent_lv": levels["talent_lv"], "equip": equip}
