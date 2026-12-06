# Combat power calculation, matching the client's formula.

from typing import Optional
import math
import os
import gamedata

# The folder with the coefficient tables of the game's combat power formula, one file for each table.
_DATA_DIR = os.path.join(gamedata.DATA_DIR, "combat_effectiveness")

# The scale of the type 2 attributes, 1e-4, as in the game's own formula.
RADIO = 1e-4


# The table `name` from the coefficient folder.
def _load(name: str):
    path = os.path.join(_DATA_DIR, f"{name}.json")
    return gamedata.read_json(path)


# The general coefficients: the factor, the offset and the exponent of the final power.
_general_coeff_row = _load("general_coeff")[0]
# Character id -> the power factor of each advance level.
_advance_coeff = _load("advance_coeff")
# Weapon id -> the power factor of each weapon advance level.
_equip_coeff = _load("equip_coeff")
# The power factor of each talent level.
_talent_coeff = _load("talent_coeff")
# Ancient mark id -> its power factor for each quality.
_puzzle_coeff = _load("puzzle_coeff")
# The tables of the attributes: what a character, a weapon and a talent give at each level.
# They were dumped from the game, which builds the attribute list the same way.
_attr_tables = _load("attr_tables")
# Attribute id -> how the attribute counts in the score: its type of calculation and its coefficient.
_attr_coeff = _load("attr_coeff")
# The rows of the base skill coefficients, one for each skill slot.
_base_skill_coeff_rows = _load("base_skill_coeff")
# Skill slot (counted from 1) -> its power factor for each skill level.
_base_skill_coeff_by_index = {row["Index"]: row["Coeff"] for row in _base_skill_coeff_rows}

print(f"[combat_power] STARTUP: loaded coefficient tables from {_DATA_DIR} "
      f"(general={len(_general_coeff_row.get('Coeff', []))}, "
      f"advance={len(_advance_coeff)}, equip={len(_equip_coeff)}, "
      f"talent={len(_talent_coeff)}, attr={len(_attr_coeff)}, "
      f"base_skill={len(_base_skill_coeff_by_index)})", flush=True)


# The level of a character counted across breakthroughs, as the game's formula uses it.
def calc_real_lv(buddy_lv: int, buddy_break: int) -> int:
    return 5 * buddy_break ** 2 + 55 * buddy_break + buddy_lv - 60


# The attributes of a character as the game builds them, as a table from attribute id to value.
# They come from the character's level and breakthrough, its advance, its talent, its weapon and its ancient marks.
# The fixed values of the marks are added and their ratios multiply.
def build_attr_list(buddy_id: int, buddy_lv: int, buddy_break: int, buddy_advance: int, talent_lv: int,
                    weapon_id: Optional[int] = None, weapon_lv: int = 1, weapon_break_lv: int = 1, puzzle_list: Optional[list] = None) -> dict:
    t = _attr_tables
    attrs = {}
    break_row = (t["buddy"].get(str(buddy_id)) or {}).get(str(buddy_break))
    if break_row:
        last_max = t["buddy_max_level"].get(str(buddy_break - 1), 0) if buddy_break > 1 else 0
        attr_lv = buddy_lv - last_max
        for aid, base in break_row["base"].items():
            attrs[int(aid)] = base + break_row["per"].get(aid, 0) * attr_lv
    for lv in range(1, (buddy_advance or 1) + 1):
        for aid, val in ((t["advance"].get(str(buddy_id)) or {}).get(str(lv)) or {}).items():
            attrs[int(aid)] = attrs.get(int(aid), 0) + val
    for lv in range(1, (talent_lv or 0) + 1):
        row = (t["talent"].get(str(buddy_id)) or {}).get(str(lv))
        if row and row[1] == 0:
            attrs[row[0]] = attrs.get(row[0], 0) + row[2]
    if weapon_id is not None:
        w_row = (t["equip"].get(str(weapon_id)) or {}).get(str(weapon_break_lv))
        if w_row:
            last_max = t["equip_max_level"].get(str(weapon_break_lv - 1), 0) if weapon_break_lv > 1 else 0
            w_lv = weapon_lv - last_max
            for aid, base in w_row["base"].items():
                attrs[int(aid)] = attrs.get(int(aid), 0) + base + w_row["per"].get(aid, 0) * w_lv
    if puzzle_list:
        fixed, ratio = {}, {}
        for puzzle in puzzle_list:
            for row_id in puzzle.get("attr_list") or []:
                row = _puzzle_attr_rows.get(int(row_id))
                if row:
                    (fixed if row["AttrType"] == 0 else ratio)[row["AttrId"]] = \
                        (fixed if row["AttrType"] == 0 else ratio).get(row["AttrId"], 0) + row["AttrValue"]
        for aid, val in fixed.items():
            attrs[aid] = attrs.get(aid, 0) + val
        for aid, val in ratio.items():
            attrs[aid] = attrs.get(aid, 0) * (1 + val / 10000)
    return attrs


# The attribute rows of the ancient marks, as a table from row id to row.
def _load_puzzle_attr_rows() -> dict:
    path = os.path.join(gamedata.DATA_DIR, "puzzle_cfg.json")
    return {int(k): v for k, v in gamedata.read_json(path)["attrs"].items()}


# Ancient mark attribute row id -> its attribute, its value and whether the value is fixed or a ratio.
_puzzle_attr_rows = _load_puzzle_attr_rows()


# The score of the attribute list `attr_list`, which each attribute changes by the way its type of calculation says.
def calc_attr_score(attr_list: dict) -> float:
    total = 1.0
    temp = 0.0
    for attr_id_str, cfg in _attr_coeff.items():
        attr_id = int(attr_id_str)
        val = attr_list.get(attr_id, 0)
        cal_type = cfg["CalType"]
        coeff = cfg["Coeff"]
        if cal_type == 1:
            score = coeff * val
            total *= score
        elif cal_type == 2:
            if temp == 0:
                temp = 1
            score = coeff * RADIO * val
            temp *= score
        elif cal_type == 3:
            score = 1 + val * coeff / 10000
            total *= score
        elif cal_type == 4:
            score = (val + coeff) / coeff
            total *= score
        elif cal_type == 5:
            attr_id_coeff = max(1 - val / 10000, 0)
            score = (coeff[0] + coeff[1]) / (coeff[1] + coeff[0] * attr_id_coeff)
            total *= score
    if temp != 0:
        total *= (1 + temp)
    return total


# The power factor of the character's advance, 1.0 when the character has no table.
def calc_advance_score(buddy_id: int, buddy_advance: int) -> float:
    row = _advance_coeff.get(str(buddy_id))
    if not row:
        return 1.0
    coeff = row["Coeff"]
    idx = max(1, min(buddy_advance, len(coeff)))
    return coeff[idx - 1]


# The power from the levels of the base skills, added up slot by slot; `skill_slot_levels` starts at slot 1.
def calc_base_skill_score(skill_slot_levels: list) -> float:
    total = 0.0
    for position, lv in enumerate(skill_slot_levels, start=1):
        coeffs = _base_skill_coeff_by_index.get(position)
        if not coeffs:
            continue
        lv_clamped = max(1, min(lv, len(coeffs)))
        total += coeffs[lv_clamped - 1]
    return total


# The power factor of the weapon at the advance `equip_advance`, 1.0 without a weapon or a table.
def calc_equip_score(weapon_id: int, equip_advance: int) -> float:
    if weapon_id is None:
        return 1.0
    row = _equip_coeff.get(str(weapon_id))
    if not row:
        return 1.0
    coeff = row["Coeff"]
    idx = max(1, min(equip_advance, len(coeff)))
    return coeff[idx - 1]


# The power factor of gemstones, which this server does not count, so it is always 1.0.
def calc_equip_gemstone_score(gemstone_list=None) -> float:
    return 1.0


# The power factor of the talent level, 1.0 for none or one beyond the table.
def calc_equip_talent_score(talent_lv: int) -> float:
    if not talent_lv or talent_lv < 1 or talent_lv > len(_talent_coeff):
        return 1.0
    return _talent_coeff[talent_lv - 1]


# The power factor of the placed ancient marks, multiplied mark by mark by their quality.
def calc_puzzle_score(puzzle_list: Optional[list] = None) -> float:
    coeff = 1.0
    for puzzle in puzzle_list or []:
        row = _puzzle_coeff.get(str(puzzle["id"]))
        if row:
            coeff *= row["Coeff"].get(str(puzzle["quality"]), 1.0)
    return coeff


# The combat power of a character, as the game's formula gives it, rounded up.
# It multiplies the scores of the attributes, the advance, the skills, the weapon, the talent and the marks.
# The product is raised to the exponent of the general row, 0.5 when the row has none.
def calc_buddy_final_score(buddy_id: int, buddy_lv, buddy_break, buddy_advance,
                            skill_slot_levels, weapon_id, weapon_break_lv,
                            talent_lv, puzzle_list=None, weapon_lv: int = 1, weapon_advance: int = 1) -> int:
    real_lv = calc_real_lv(buddy_lv, buddy_break)
    attr_list = build_attr_list(buddy_id, buddy_lv, buddy_break, buddy_advance, talent_lv,
                                weapon_id, weapon_lv, weapon_break_lv, puzzle_list)

    attr_score = calc_attr_score(attr_list)
    advance_score = calc_advance_score(buddy_id, buddy_advance)
    skill_score = calc_base_skill_score(skill_slot_levels)
    equip_score = calc_equip_score(weapon_id, weapon_advance)
    gemstone_score = calc_equip_gemstone_score()
    talent_score = calc_equip_talent_score(talent_lv)
    puzzle_score = calc_puzzle_score(puzzle_list)

    coeff = _general_coeff_row["Coeff"]
    exponent = coeff[2] if len(coeff) > 2 else 0.5
    product = (attr_score * advance_score * skill_score * equip_score
               * gemstone_score * talent_score * puzzle_score)
    n_power = math.ceil(coeff[0] * (product ** exponent) + coeff[1])
    return n_power
