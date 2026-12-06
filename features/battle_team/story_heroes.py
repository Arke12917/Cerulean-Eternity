# The heroes the story makes join the squad: the chapter 3 floors' and the main story of chapter 1.

from typing import Optional

from features.battle_team import data as squad_data
from features.fight_rooms import data as fight_rooms
from features.story_data import chapter1 as story_ch1
from features.story_data import storychap


# Chapter 3 floor -> (place, character) of the hero that the story makes join the squad on that floor.
# A floor preset that bans a character makes that character the hero who joins, in the first banned place.
# The place defaults to 2 when the preset bans no place.
def _chapter3_sub_heroes() -> dict:
    heroes = {}
    try:
        stage = str(fight_rooms.CHAPTER3_FILE.get("point_id") or "")
        for floor in (squad_data.CHAPTER_TEAMS.get(stage) or []):
            if not isinstance(floor, dict):
                continue
            banned = floor.get("BanBuddy") or []
            if not banned:
                continue
            place = next((index + 1 for index, flag in enumerate(floor.get("BanPos") or []) if flag), 2)
            heroes[floor.get("FloorIdx", 0)] = (place, int(banned[0]))
        if heroes:
            print(f"[fs] STARTUP: ch3 scripted sub-hero join -- {heroes} (floor_idx -> (pos, buddy_id))")
    except Exception as error:
        heroes = {}
        print(f"[fs] WARNING: could not build ch3 sub-hero-join table: {error}")
    return heroes


CHAPTER3_SUB_HEROES = _chapter3_sub_heroes()    # floor index -> the hero who joins, which the story scripts

STAGE_RULE_BASE = storychap.STAGE_RULE_BASE    # the number a stage's own squad rule is kept under, plus the stage's id


# The place and the character a squad rule `cfg` keeps free for a hero that a scene brings in during the fight, or None.
# A rule that bans a character names that hero. The place is the standby place, else the banned place.
# The client preloads the arriving hero by indexing the standby list with the place of the room's join events, so that is the place the event names.
# The banned places only say which seats the lineup closes, and may close more than the join seat (chapter 7 EX, ex7-6: seats 2 and 3, the join is at 3).
def sub_hero_slot(cfg: Optional[dict]) -> Optional[tuple]:
    if not cfg or not cfg.get("BanBuddy"):
        return None
    banned = cfg["BanBuddy"]
    place = next((index + 1 for index, flag in enumerate(cfg.get("StandbyId") or []) if flag), None)
    if place is None:
        place = next((index + 1 for index, flag in enumerate(cfg.get("BanPos") or []) if flag), None)
    return (place, int(banned[0])) if place is not None else None


# The hero that chapter 1's main story brings into the squad on the floor `floor_idx` of the stage `point_id`.
# The answer is (place, character, stage, floor), or None when the stage is not chapter 1's main story or the floor brings in nobody.
# The floor's own rule is read first, then the rule of each stage on the floor. Stage 1-7 keeps a place free for Ninsar,
# but she joins after the intro of stage 1-8, when the run is on a stage whose rule has no free place because it locks her in from the start.
def chapter1_sub_hero(point_id: Optional[int], floor_idx: Optional[int]) -> Optional[tuple]:
    if point_id != story_ch1.EPISODE_ID or not floor_idx:
        return None
    stage_rules = [STAGE_RULE_BASE + int(stage) for stage, info in story_ch1.NODE_TO_FLOOR.items() if info["floor_idx"] == floor_idx]
    for rule in [floor_idx] + stage_rules:
        slot = sub_hero_slot(storychap.floor_team_cfg(point_id, rule))
        if slot:
            return (slot[0], slot[1], point_id, floor_idx)
    return None
