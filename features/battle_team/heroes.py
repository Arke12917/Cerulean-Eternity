# Builds the squad message of a fight. Both servers build it, so the same inputs must give the same message.
# The game server sends it before the game loads the scene; the fight server resends it to games that connect without it.

from typing import Callable, Optional

from features.wardrobe import outfits
from features.roster import potential_toggle
from features.seer_level import seer
from features.roster import skill_levels
import state_store
from features.ancient_marks import board as mark_board
from features.assist import limits as assist_limits
from features.battle_team import data
from features.brute_force import data as brute_data
from features.wardrobe import rules as wardrobe_rules


# The outfit a character wears in a fight: the one worn, else the default, also when it cannot be read.
def worn_outfit(account_id: str, character: int) -> int:
    default = data.OUTFITS.get(character, data.STARTER_OUTFIT)
    row = data.CHARACTERS.get(character)
    if not account_id or not row:
        return default
    try:
        return outfits.worn_by_account(account_id, row)
    except Exception:
        return default


# The weapon outfit shown in a fight: the worn and owned one, or 0, also when it cannot be read.
def worn_weapon_outfit(account_id: str, character: int) -> int:
    if not account_id:
        return 0
    try:
        return wardrobe_rules.worn_weapon_skin(account_id, character)
    except Exception:
        return 0


# A character's saved levels and equipped weapon, as the squad message has them; level 1 without an account.
# `potentials` limits the potential levels a run was started with.
def own_stats(account_id: str, character: int, potentials: Optional[dict] = None) -> dict:
    if not account_id:
        return {"lv": 1, "break_lv": 1, "advance_lv": 1, "talent_lv": 1}
    progress = state_store.get_buddy_progress(account_id, character)
    stats = {
        "lv": progress["lv"],
        "break_lv": progress["break_lv"],
        # potentials switched off on the character screen are sent as never gained
        "advance_lv": potential_toggle.effective_advance(account_id, character, progress["advance"], potentials),
        "talent_lv": max(progress["talent_lv"], min(5, max(0, progress["break_lv"] - 1))),
    }
    weapon = state_store.get_equipped_instance_id(account_id, character)
    if weapon is not None:
        saved = state_store.get_instance(account_id, weapon)
        if saved is not None:
            stats["equip_data"] = {"id": saved["weapon_id"], "lv": saved["lv"], "break_lv": saved["break_lv"],
                                   "advance_lv": saved["advance"]}
    return stats


# A stage's floor presets, most likely floor first. Most stages list their floors in order; two name them.
def _floor_presets(floors, floor_number, tutorial_floor) -> list:
    if isinstance(floors, dict):
        presets = list(floors.values())
        if floor_number is not None and str(floor_number) in floors:
            presets = [floors[str(floor_number)]] + [preset for key, preset in floors.items()
                                                     if key != str(floor_number)]
        return presets
    presets = list(floors)
    wanted = floor_number if floor_number is not None else tutorial_floor
    index = wanted - 1 if wanted else -1
    if 0 <= index < len(presets):
        presets = [presets[index]] + [preset for number, preset in enumerate(presets) if number != index]
    return presets


# The preset hero a stage forces for a trial character, or None if the stage has none.
def _preset_hero(character: int, stage, floor_number, tutorial_floor) -> Optional[dict]:
    if not data.CHAPTER_TEAMS or stage is None:
        return None
    floors = data.CHAPTER_TEAMS.get(str(stage))
    if not floors:
        return None
    for preset in _floor_presets(floors, floor_number, tutorial_floor):
        if isinstance(preset, dict):
            heroes = preset.get("BuddyRobot") or {}
            if str(character) in heroes:
                return data.PRESET_HEROES.get(str(heroes[str(character)]))
    return None


# A preset hero's weapon in the squad message's fields.
def _preset_weapon(preset: dict) -> dict:
    weapon = {"id": preset["EquipId"], "lv": preset.get("EquipLv", 1), "break_lv": preset.get("EquipBreakLv", 1),
              "advance": preset.get("EquipAdvanceLv", 1), "advance_lv": preset.get("EquipAdvanceLv", 1)}
    if preset.get("Gemstone"):
        weapon["gemstone_list"] = preset["Gemstone"]
    return weapon


# A preset hero's Ancient Marks, from three lists that run side by side.
def _preset_marks(preset: dict) -> list:
    qualities = preset.get("PuzzleQuality") or []
    attributes = preset.get("AttrList") or []
    return [{"id": mark, "quality": qualities[index] if index < len(qualities) else 0,
             "attr_list": attributes[index] if index < len(attributes) else []}
            for index, mark in enumerate(preset.get("PuzzleId") or []) if mark]


# A trial character's preset levels, outfit, weapon and marks for a fixed-squad stage, or None for other stages.
# The game never fills these in for a real fight, so the server must send them.
# `_out_skill_lv` holds the preset skill level, which the caller takes out.
def trial_stats(character: int, *, point_id: int, story_point_id: Optional[int], story_floor_num: Optional[int],
                buddy_teach_floor_idx: int) -> Optional[dict]:
    preset = _preset_hero(character, point_id or story_point_id, story_floor_num, buddy_teach_floor_idx)
    if not preset:
        return None
    stats = {
        "lv": preset.get("Lv", 1),
        "break_lv": preset.get("BreakLv", 1),
        "advance_lv": preset.get("AdvanceLv", 1),
        "talent_lv": preset.get("TalentLv", 0),
        "power": preset.get("Power", 0),
        "fashion": preset.get("FashionId") or data.OUTFITS.get(character, data.STARTER_OUTFIT),
    }
    if preset.get("EquipId"):
        if preset.get("WeaponFashionId"):
            stats["equip_fashion"] = preset["WeaponFashionId"]
        stats["equip_data"] = _preset_weapon(preset)
    marks = _preset_marks(preset)
    if marks:
        stats["puzzle_graph"] = {"puzzle_place_infos": marks}
    stats["_out_skill_lv"] = preset.get("OutSkillLv", 1)
    return stats


# The friend's support character picked on the squad screen, or None if this one was never picked.
# It has its owner's levels, held to the borrower's Seer level, and the owner's outfits and Ancient Marks.
def support_hero(account_id: str, character: int) -> Optional[dict]:
    profile = state_store.load_profile(account_id) if account_id else {}
    pick = profile.get("assist_pick") or {}
    owner = pick.get("owner")
    if not owner or int(pick.get("buddy_id") or 0) != int(character):
        return None
    build = assist_limits.owner_build(owner, character, seer.level_in_profile(profile))
    hero = {"id": character, "lv": build["lv"], "break_lv": build["break_lv"],
            "advance_lv": potential_toggle.effective_advance(owner, character, build["advance"]),
            "talent_lv": build["talent_lv"]}
    if build["equip"]:
        weapon = build["equip"]
        hero["equip_data"] = {"id": weapon["id"], "lv": weapon["lv"], "break_lv": weapon["break_lv"],
                              "advance_lv": weapon["advance"]}
    hero["fashion"] = worn_outfit(owner, character)
    marks = mark_board.build_graph(character, state_store.get_puzzles(owner))
    if marks["puzzle_place_infos"]:
        hero["puzzle_graph"] = marks
    weapon_outfit = worn_weapon_outfit(owner, character)
    if weapon_outfit:
        hero["equip_fashion"] = weapon_outfit
    return hero


# The skill entries of ids at one level.
def _skills(ids: list, level: int) -> list:
    return [{"id": skill, "lv": level} for skill in ids]


# The number a squad place is sent with: the player's hero number for the main place.
def _hero_uuid(place: int, main_place: int, hero_uuid: int) -> int:
    return (hero_uuid or 1) if place == main_place else data.SUPPORT_HERO_UUID_BASE + place


# One of the player's own or a preset trial hero, with its skills.
def _member_data(account_id: str, character: int, trial: Optional[dict], potentials: Optional[dict]) -> dict:
    if trial is not None:
        skill_level = trial.pop("_out_skill_lv", 1)
        hero = {"id": character, **trial}
        hero.setdefault("fashion", data.OUTFITS.get(character, data.STARTER_OUTFIT))
        effects = _skills(data.SKILL_EFFECTS.get(character, []), skill_level)
    else:
        skill_level = 1
        hero = {"id": character, **own_stats(account_id, character, potentials)}
        hero["fashion"] = worn_outfit(account_id, character)
        marks = mark_board.build_graph(character, state_store.get_puzzles(account_id))
        if marks["puzzle_place_infos"]:
            hero["puzzle_graph"] = marks
        weapon_outfit = worn_weapon_outfit(account_id, character)
        if weapon_outfit:
            hero["equip_fashion"] = weapon_outfit
        effects = [{"id": effect, "lv": skill_levels.level(account_id, character, effect, hero["advance_lv"])}
                   for effect in data.SKILL_EFFECTS.get(character, [])] if account_id else []
    hero["skill_data"] = _skills(data.BUTTON_SKILLS.get(character, []), skill_level) + effects
    return hero


# The hero entry of one squad member, or None for an empty place or an unpicked support character.
def _member(member: dict, main_place: int, account_id: str, hero_uuid: int, stage_info: dict, potentials: Optional[dict],
            trial_characters: list, log) -> Optional[dict]:
    character = member.get("buddy_id")
    place = member.get("pos", 1)
    if not character:
        return None
    if member.get("buddy_type") == data.SUPPORT_MEMBER:
        hero = support_hero(account_id, character)
        if hero is None:
            if log:
                log(f"[team] support character {character} at pos {place} was never picked -- slot left empty")
            return None
        hero["skill_data"] = _skills(data.BUTTON_SKILLS.get(character, []), 1)
        return {"pos": place, "uuid": _hero_uuid(place, main_place, hero_uuid),
                "type": data.HERO_TYPES[data.SUPPORT_MEMBER], "data": hero}
    trial = None
    if member.get("buddy_type") == data.TRIAL_MEMBER:
        trial = trial_stats(character, **stage_info)
    if trial is not None:
        trial_characters.append(character)
    hero = _member_data(account_id, character, trial, potentials)
    return {"pos": place, "uuid": _hero_uuid(place, main_place, hero_uuid),
            "type": data.HERO_TYPES.get(member.get("buddy_type"), data.OWN_HERO), "data": hero}


# The single starting hero a fight without a squad gets.
def _starter(account_id: str, hero_uuid: int) -> dict:
    return {"pos": 1, "uuid": hero_uuid or 1, "type": data.OWN_HERO,
            "data": {"id": data.STARTER_CHARACTER, **own_stats(account_id, data.STARTER_CHARACTER),
                     "fashion": data.STARTER_OUTFIT,
                     "skill_data": _skills(data.BUTTON_SKILLS.get(data.STARTER_CHARACTER, []), 1)}}


# The squad message body: {"main_pos", "hero_list"}. `fight_team` is the squad chosen and `log` may be None.
# `hero_uuid` is the account's hero number; the rest name the stage and floor, for preset squads.
def squad_body(*, fight_team: Optional[dict], account_id: str, hero_uuid: int, point_id: Optional[int] = None, story_point_id: Optional[int] = None,
               story_floor_num: Optional[int] = None, buddy_teach_floor_idx: int = 1, log: Optional[Callable] = None) -> dict:
    main_place = 1
    heroes, trial_characters = [], []
    # an endless run keeps the potential switches it started with
    potentials = (potential_toggle.run_limits(account_id)
                  if account_id and point_id in brute_data.STAGES else None)
    stage_info = {"point_id": point_id, "story_point_id": story_point_id, "story_floor_num": story_floor_num,
                  "buddy_teach_floor_idx": buddy_teach_floor_idx}
    if fight_team and fight_team.get("buddys"):
        main_place = fight_team.get("main_pos", 1)
        for member in fight_team["buddys"]:
            hero = _member(member, main_place, account_id, hero_uuid, stage_info, potentials, trial_characters, log)
            if hero is not None:
                heroes.append(hero)
        if log:
            trials = f", trial-preset stats for {trial_characters}" if trial_characters else ""
            log(f"[team] built REAL fight_team ({len(heroes)} buddies, main_pos={main_place}{trials})")
    if not heroes:
        if log:
            log("[team] no fight_team -- single starter hero")
        heroes = [_starter(account_id, hero_uuid)]
        main_place = 1
    return {"main_pos": main_place, "hero_list": heroes}
