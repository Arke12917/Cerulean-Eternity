# The squad of one fight: who is in it, who joins or leaves, and the skills it brings.

from typing import Optional
from features.story_data import chapter3 as story_ch3
from features.battle_team import data as squad_data, heroes as squad, story_heroes
from features.fight_rooms import data as fight_rooms

from features.battle_team.fight_skills import TeamSkills
from features.battle_team.fight_appoint import AppointChar


# The squad roster of one fight connection.
class TeamRoster(TeamSkills, AppointChar):
    # `fight` is the fight session whose squad this is.
    def __init__(self, fight) -> None:
        self._fight = fight    # the fight session this belongs to
        self._team_heroes_by_pos: dict = {}    # the squad's hero entries by slot, none until the squad is built
        self.team_buddy_ids: list = []    # the buddy ids of the heroes in the squad, none until the squad is built

    # The stat fields of the account's own hero `buddy_id`, with the potential limits of the run.
    def _hero_stat_fields(self, buddy_id: int):
        return squad.own_stats(self._fight.account_id, buddy_id, self._fight.combat._run_potentials())

    # The preset stat fields of the trial hero `buddy_id` of the stage the fight is on, or None when there is no preset.
    def _trial_hero_data_fields(self, buddy_id: int):
        return squad.trial_stats(
            buddy_id,
            point_id=self._fight.current_point_id,
            story_point_id=self._fight._story_point_id,
            story_floor_num=self._fight._story_floor_num,
            buddy_teach_floor_idx=self._fight._buddy_teach_floor_idx)

    # Builds the squad of the fight, remembers its heroes and sends it unless the gate already sent it.
    # The heroes by uuid and by slot are rebuilt, and heroes that left the squad are forgotten.
    def _push_create_battle_team(self) -> None:
        self.team_buddy_ids = []
        try:
            body = squad.squad_body(
                fight_team=self._fight.fight_team, account_id=self._fight.account_id,
                hero_uuid=self._fight.hero_uuid, point_id=self._fight.current_point_id,
                story_point_id=self._fight._story_point_id,
                story_floor_num=self._fight._story_floor_num,
                buddy_teach_floor_idx=self._fight._buddy_teach_floor_idx,
                log=self._fight.log)
            heroes = body["hero_list"]
            self.team_buddy_ids = [h["data"]["id"] for h in heroes]
            self._fight._hero_uuid_to_buddy_id = {h["uuid"]: h["data"]["id"] for h in heroes}
            self._team_heroes_by_pos = {h["pos"]: h for h in heroes}
            self._fight._left_slots = {}
            if getattr(self._fight, "_team_pushed_by_gate", False):
                self._fight.log(f"[fs] gs2c_create_battle_team already sent by gate "
                         f"({len(heroes)} hero(es)) -- bookkeeping only")
                return
            self._fight.push("gs2c_create_battle_team", body)
            self._fight.log(f"[fs] pushed gs2c_create_battle_team "
                     f"({len(heroes)} hero(es), main_pos={body['main_pos']})")
        except Exception as e:
            self._fight.log(f"[fs] push create_battle_team failed: {e}")

    # The floor's scripted sub hero as (slot, buddy, stage, floor index), or None: a chapter 3 floor's, a story machine's, else chapter 1's.
    def _sub_hero_cfg(self) -> Optional[tuple]:
        if self._fight._ch3_node_id:
            _fidx = (story_ch3.STORY.node_floors.get(self._fight._ch3_node_id) or {}).get("floor_idx")
            _cfg = story_heroes.CHAPTER3_SUB_HEROES.get(_fidx)
            if not _cfg:
                return None
            return (_cfg[0], _cfg[1], story_ch3.STORY.point_id or fight_rooms.CHAPTER3_FILE.get("point_id"), _fidx)
        _sh = getattr(self._fight.stage_machine._ss_machine(), "sub_hero", None)
        if _sh:
            return _sh()
        return story_heroes.chapter1_sub_hero(self._fight._story_point_id, self._fight._story_floor_num)

    # Lets the floor's scripted sub hero join the squad at `slot` once, with trial stats when the stage has them.
    # A slot other than the floor's reserved one is ignored on a side story. A slot the lineup already filled is left alone:
    # chapter 1's stages 1-8 and 1-9 lock Ninsar in place 3 from the start, yet the intro of 1-8 still sends her join.
    def _push_ch3_sub_hero_join(self, slot: int) -> None:
        _scfg = self._sub_hero_cfg()
        if not _scfg:
            self._fight.log(f"[fs] hero_go_out: no scripted sub-hero configured for this floor "
                     f"(ch3 node {self._fight._ch3_node_id} / story chapter point {self._fight.current_point_id}) -- ignored")
            return
        _cfg_pos, _buddy_id, _pt, _fidx = _scfg
        if slot and not self._fight._ch3_node_id and slot != _cfg_pos:
            self._fight.log(f"[fs] hero_go_out: slot {slot} is not the floor's reserved slot {_cfg_pos} (buddy {_buddy_id}) -- ignored")
            return
        _pos = slot or _cfg_pos
        if _pos in self._fight._ch3_sub_hero_joined:
            self._fight.log(f"[fs] hero_go_out: sub-hero {_buddy_id} already pushed for "
                     f"slot {_pos} this session -- not re-pushing")
            return
        if _pos in self._team_heroes_by_pos and _pos not in self._fight._left_slots:
            self._fight.log(f"[fs] hero_go_out: slot {_pos} already holds a hero of the squad -- not joining sub-hero {_buddy_id}")
            return
        _data = self._sub_hero_data(_buddy_id, _pt, _fidx)
        _uuid = 2000 + _pos
        _main_pos = (self._fight.fight_team or {}).get("main_pos", 1)
        body = {
            "replace_id": _uuid,
            "hero": {"pos": _pos, "uuid": _uuid, "type": 1, "data": _data},
            "replace_type": 1,
            "main_pos": _main_pos,
        }
        try:
            self._fight.push("gs2c_replace_battle_team", body)
        except Exception as e:
            self._fight.log(f"[fs] push gs2c_replace_battle_team failed: {e}")
            return
        self._note_sub_hero_joined(_pos, _uuid, _buddy_id, body["hero"])
        try:
            self._push_battle_skill()
        except Exception as e:
            self._fight.log(f"[fs] post-join _push_battle_skill failed: {e}")
        self._fight.log(f"[fs] pushed gs2c_replace_battle_team -- ch3 sub-hero "
                 f"buddy {_buddy_id} joined at pos {_pos} (uuid {_uuid}, "
                 f"main_pos {_main_pos}, lv {_data.get('lv')}, "
                 f"{'trial-preset' if 'power' in _data else 'account'} stats)")

    # The hero data a joining sub hero is sent with: the trial stats when the stage presets them, else the account's own.
    # The skills are the hero's button skills and their effects at the level the stats come with.
    def _sub_hero_data(self, buddy_id: int, point_id: int, floor_idx: int) -> dict:
        _tf = squad.trial_stats(
            buddy_id, point_id=point_id, story_point_id=None,
            story_floor_num=floor_idx, buddy_teach_floor_idx=1)
        if _tf is not None:
            _skill_lv = _tf.pop("_out_skill_lv", 1)
        else:
            _tf = squad.own_stats(self._fight.account_id, buddy_id, self._fight.combat._run_potentials())
            _skill_lv = 1
        _data = {"id": buddy_id, **_tf}
        _data.setdefault(
            "fashion", squad_data.OUTFITS.get(buddy_id, squad_data.STARTER_OUTFIT))
        _sk = [{"id": s, "lv": _skill_lv}
               for s in squad_data.BUTTON_SKILLS.get(buddy_id, [])]
        _sk += [{"id": e, "lv": _skill_lv}
                for e in squad_data.SKILL_EFFECTS.get(buddy_id, [])]
        _data["skill_data"] = _sk
        return _data

    # Records that the sub hero `buddy_id` joined at `pos` as the hero entry `hero` with the unit id `uuid`.
    # The squad lists, the slots that were left and the unit-to-hero map all take it.
    def _note_sub_hero_joined(self, pos: int, uuid: int, buddy_id: int, hero: dict) -> None:
        self._fight._ch3_sub_hero_joined.add(pos)
        self._team_heroes_by_pos[pos] = hero
        self._fight._left_slots.pop(pos, None)
        if buddy_id not in getattr(self, "team_buddy_ids", []):
            self.team_buddy_ids = list(getattr(self, "team_buddy_ids", [])) + [buddy_id]
        self._fight._hero_uuid_to_buddy_id[uuid] = buddy_id

    # The slot of the hero the player controls now: the main slot, or the slot of the sub hero taken over.
    def _controlled_pos(self) -> int:
        _main_pos = (self._fight.fight_team or {}).get("main_pos", 1)
        _active = self._fight._active_hero_uuid or self._fight.hero_uuid
        if _active == self._fight.hero_uuid or not isinstance(_active, int):
            return _main_pos
        if 2000 < _active < 2100:
            return _active - 2000
        return _main_pos

    # Takes the hero at `slot` out of the squad and hands the control to another, unless it is the only one left.
    def _push_team_hero_leave(self, slot: int) -> None:
        ent = self._team_heroes_by_pos.get(slot)
        if ent is None:
            self._fight.log(f"[fs] hero_go_out(slot={slot}, leave): no hero at that slot -- ignored")
            return
        if slot in self._fight._left_slots:
            self._fight.log(f"[fs] hero_go_out(slot={slot}, leave): already out of the squad -- ignored")
            return
        ctrl = self._controlled_pos()
        others = [p for p in sorted(self._team_heroes_by_pos) if p != slot and p not in self._fight._left_slots]
        if not others:
            self._fight.log(f"[fs] hero_go_out(slot={slot}, leave): the only hero in the squad -- ignored")
            return
        new_main = ctrl if ctrl in others else others[0]
        body = {"replace_id": ent["uuid"], "hero": {"pos": slot, "uuid": ent["uuid"], "type": 1}, "replace_type": 2, "main_pos": new_main}
        try:
            self._fight.push("gs2c_replace_battle_team", body)
        except Exception as e:
            self._fight.log(f"[fs] hero_go_out leave push failed: {e}")
            return
        self._fight._left_slots[slot] = ent
        self._fight._ch3_sub_hero_joined.discard(slot)
        new_uuid = self._team_heroes_by_pos[new_main]["uuid"]
        self._fight._active_hero_uuid = new_uuid if new_main != (self._fight.fight_team or {}).get("main_pos", 1) else self._fight.hero_uuid
        _bid = (ent.get("data") or {}).get("id")
        self.team_buddy_ids = [b for b in getattr(self, "team_buddy_ids", []) if b != _bid]
        try:
            self._push_battle_skill()
        except Exception as e:
            self._fight.log(f"[fs] post-leave _push_battle_skill failed: {e}")
        self._fight.log(f"[fs] hero_go_out leave: buddy {_bid} (slot {slot}, uuid {ent['uuid']}) left the squad, control -> slot {new_main} -- pushed gs2c_replace_battle_team GOBACK")

    # Puts the hero that left `slot` back into the squad.
    def _push_team_hero_rejoin(self, slot: int) -> None:
        ent = self._fight._left_slots.get(slot)
        if ent is None:
            return
        body = {"replace_id": ent["uuid"], "hero": ent, "replace_type": 1, "main_pos": (self._fight.fight_team or {}).get("main_pos", 1)}
        try:
            self._fight.push("gs2c_replace_battle_team", body)
        except Exception as e:
            self._fight.log(f"[fs] hero_go_out rejoin push failed: {e}")
            return
        del self._fight._left_slots[slot]
        _bid = (ent.get("data") or {}).get("id")
        if _bid and _bid not in getattr(self, "team_buddy_ids", []):
            self.team_buddy_ids = list(getattr(self, "team_buddy_ids", [])) + [_bid]
        try:
            self._push_battle_skill()
        except Exception as e:
            self._fight.log(f"[fs] post-rejoin _push_battle_skill failed: {e}")
        self._fight.log(f"[fs] hero_go_out rejoin: buddy {_bid} back at slot {slot} (uuid {ent['uuid']}) -- pushed gs2c_replace_battle_team GOOUT")

    # Takes the team the player picked again, as `body` of the request `proto_name` says, and sends the squad and its skills anew.
    def _adopt_repicked_team(self, body: dict, proto_name: str) -> None:
        _new_team = body.get("fight_team")
        if _new_team and _new_team.get("buddys"):
            self._fight.fight_team = _new_team
            self._fight._team_pushed_by_gate = False
            self._push_create_battle_team()
            self._push_battle_skill()
            self._fight.log(f"[fs] {proto_name} -- applied re-picked fight_team "
                     f"(id={_new_team.get('id')}, "
                     f"{len(_new_team['buddys'])} buddies, "
                     f"main_pos={_new_team.get('main_pos', 1)}) -- re-pushed "
                     f"gs2c_create_battle_team + gs2c_battle_skill")
