# The achievement notes of a fight: what a room or a fight end counts for the account.

from typing import TYPE_CHECKING
from features.story_data import chapter2 as story_ch2, chapter3 as story_ch3
from features.fight_rooms import data as fight_rooms
import state_store
from core import seri
from features.achievements import rules as achievement_rules

if TYPE_CHECKING:
    from fighted import Session as FightSession


# The achievement notes of one fight connection.
class AchievementNotes:
    # `fight` is the fight session whose notes these are.
    def __init__(self, fight: "FightSession") -> None:
        self._fight = fight    # the fight session this belongs to

    # The room numbers the room counts as for achievements: its logic number in each chapter's map, or the side story room.
    def _room_achievement_ids(self) -> set:
        ids = set()
        for _mc in (fight_rooms.MAP_CONNECT, story_ch2.STORY.map_connect, story_ch3.STORY.map_connect):
            _ln = (_mc.get(self._fight.current_floor_id) or {}).get(self._fight.current_room_num, {}).get("logic_num")
            if _ln:
                ids.add(int(_ln))
        cur = getattr(self._fight.stage_machine._ss_machine(), "_cur", None)
        if cur is not None:
            _fl, _room, _key = cur()
            if _room is not None:
                ids.add(int(_room["room_id"]))
        return ids

    # Counts the unscathed room achievements when a room is left with no hero hit and none dead, and reports their progress.
    def _note_room_exit_achievements(self) -> None:
        if not self._fight.account_id:
            return
        hit = any((self._fight._damage_tally.get(u) or {}).get(1, 0) > 0 for u in self._fight._hero_uuid_to_buddy_id)
        if hit or getattr(self._fight, "_died_hero_uuids", None):
            return
        for rid in sorted(self._room_achievement_ids()):
            achievement_rules.bump(self._fight.account_id, "unscathed_room_%d" % rid)
        gs = self._fight._gate_session()
        if gs is not None:
            gs.achievements.push_progress({1087})

    # Whether the room is the last room of an earlier chapter 3 node that the account has finished, so its fight is a replay.
    def _is_predecessor_replay(self) -> bool:
        if not self._fight._ch3_node_id or not self._fight.account_id:
            return False
        ln = (story_ch3.STORY.map_connect.get(self._fight.current_floor_id) or {}).get(self._fight.current_room_num, {}).get("logic_num")
        for nid, n in (fight_rooms.CHAPTER3_FILE.get("nodes") or {}).items():
            if ln and n.get("last_room_id") == ln and int(nid) != int(self._fight._ch3_node_id):
                if int(nid) in set(state_store.get_finished_node_ids(self._fight.account_id)):
                    return True
        return False

    # Counts the achievements a finished fight earns, from the end `body`: hero deaths, unscathed enemies and rooms, unhit magics.
    # A fight in a replayed room earns none of the unscathed ones, and the gate is told to push the progress.
    def _note_fight_end_achievements(self, body) -> None:
        try:
            if not self._fight.account_id:
                return
            args = seri.unpack(body.get("pack_args", "")) or []
            won = not (args and args[0] is False)
            deaths = len(getattr(self._fight, "_died_hero_uuids", ()) or ())
            hit = any((self._fight._damage_tally.get(u) or {}).get(1, 0) > 0 for u in self._fight._hero_uuid_to_buddy_id)
            if deaths:
                achievement_rules.bump(self._fight.account_id, "hero_deaths", deaths)
            if won and not hit and not deaths and not self._is_predecessor_replay():
                for eid in sorted(getattr(self._fight, "_scene_enemy_ids", ()) or ()):
                    achievement_rules.bump(self._fight.account_id, "unscathed_%d" % eid)
                ids = self._room_achievement_ids()
                for rid in sorted(ids):
                    achievement_rules.bump(self._fight.account_id, "unscathed_room_%d" % rid)
            if won and not self._is_predecessor_replay():
                for monster, magic in achievement_rules.UNHIT_PAIRS:
                    if monster in (getattr(self._fight, "_scene_enemy_ids", ()) or ()):
                        self._fight.log(f"[fs] hero hits by magic id this fight (1162 {monster}/{magic}): {dict(self._fight._hero_hit_magics)}")
                        if magic not in self._fight._hero_hit_magics:
                            achievement_rules.bump(self._fight.account_id, "unhit_%d_%d" % (monster, magic))
            gs = self._fight._gate_session()
            if gs is not None and (deaths or won):
                gs.achievements.push_progress({1075, 1076, 1087, 1162})
        except Exception as e:
            self._fight.log(f"[fs] fight-end achievement stats failed: {e}")
