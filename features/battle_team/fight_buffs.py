# The buffs and limits a game mode puts on the heroes of a fight.

from typing import Optional
from features.tome_of_fate import fight_data as tome_fight
from features.roster import potential_toggle
from core import seri
from features.multiverse import rules as multiverse_rules
from features.brute_force import data as brute_data


# The mode buff behaviour of the hero combat.
class ModeBuffs:
    # The potential limits of the account for a Brute Force stage, or None on any other stage.
    def _run_potentials(self):
        if self._fight.account_id and self._fight.current_point_id in brute_data.STAGES:
            return potential_toggle.run_limits(self._fight.account_id)
        return None

    # Casts the minesweeper skills the account picked on every hero when the stage starts.
    def _apply_minesweeper_buffs(self) -> None:
        gate_session = self._fight._gate_session()
        if gate_session is None:
            self._fight.log("[fs] MINESWEEPER buffs: no live gate session -- skipped")
            return
        magics = gate_session.minesweeper.battle_skills()
        hero_uuids = list(self._fight._hero_uuid_to_buddy_id.keys()) or [self._fight.hero_uuid or 1]
        cast = 0
        for magic_id, level in magics:
            for huid in hero_uuids:
                try:
                    pack_args = seri.pack(int(huid), int(huid), int(magic_id), int(level))
                    self._fight.push("gs2c_call_scene", {"method": "cast_magic", "pack_args": pack_args})
                    cast += 1
                except Exception as e:
                    self._fight.log(f"[fs] MINESWEEPER cast_magic(magic={magic_id}, hero={huid}) failed: {e}")
        self._fight.log(f"[fs] MINESWEEPER buffs: {len(magics)} magic(s) {magics} x {len(hero_uuids)} hero(es) = {cast} cast_magic")

    # Applies the buffs the account picked for an endless tier: its magics are cast on every hero, its battle buffs pushed.
    def _apply_infinite_entry_buffs(self) -> None:
        gate_session = self._fight._gate_session()
        if gate_session is None:
            self._fight.log("[fs] INFINITE entry-buffs: no live gate session -- skipped")
            return
        infinite_id = brute_data.TIER_BY_STAGE.get(self._fight.current_point_id)
        picks = (gate_session.brute_force.selected).get(infinite_id)
        buff_ids = (picks or {}).get("buff_ids") or []
        battle_buff_ids = (picks or {}).get("battle_buff_ids") or []
        if not buff_ids and not battle_buff_ids:
            self._fight.log(f"[fs] INFINITE entry-buffs: no picks for infinite_id={infinite_id} "
                     f"(episode {self._fight.current_point_id}) -- nothing to apply")
            return
        hero_uuids = list(self._fight._hero_uuid_to_buddy_id.keys()) or [self._fight.hero_uuid or 1]
        cast = 0
        for buff_id in buff_ids:
            for huid in hero_uuids:
                try:
                    pack_args = seri.pack(int(huid), int(huid), int(buff_id), 1)
                    self._fight.push("gs2c_call_scene", {
                        "method": "cast_magic",
                        "pack_args": pack_args,
                        })
                    cast += 1
                except Exception as e:
                    self._fight.log(f"[fs] INFINITE cast_magic(buff={buff_id}, hero={huid}) failed: {e}")
        if battle_buff_ids:
            try:
                blist = [
                    {"id": int(bid), "uuid": 900000 + int(bid) % 100000,
                     "state": 1, "arg": [], "level": 1, "layer": 1,
                     "round_count": 0, "source": ""}
                    for bid in battle_buff_ids
                ]
                self._fight.push("gs2c_battle_buff_list", {"buff_list": blist})
                self._fight.log(f"[fs] INFINITE entry-buffs: pushed gs2c_battle_buff_list "
                         f"({len(blist)} battle_buff(s): {battle_buff_ids})")
            except Exception as e:
                self._fight.log(f"[fs] INFINITE gs2c_battle_buff_list push failed: {e}")
        self._fight.log(f"[fs] INFINITE entry-buffs: cast {len(buff_ids)} magic modifier(s) x "
                 f"{len(hero_uuids)} hero(es) = {cast} cast_magic; "
                 f"{len(battle_buff_ids)} battle_buff(s) "
                 f"(floor {self._fight._infinite_floor_idx}, magic={buff_ids} battle={battle_buff_ids})")

    # The Tome buff row that adds the drop pool `drop_id`, or None when no row does.
    def _pool_buff_row(self, drop_id: int) -> Optional[int]:
        for row_id, row in tome_fight.OPTION_BUFFS.items():
            if row.get("Type") == 47 and int((row.get("Arg") or [0])[0] or 0) == int(drop_id):
                return row_id
        return None

    # Pushes the battle buffs the weekly stage gives to the whole stage.
    def _weekly_push_stage_buffs(self) -> None:
        ids = multiverse_rules.buff_ids(self._fight.current_point_id)
        if not ids:
            return
        blist = [{"id": int(bid), "uuid": 900000 + int(bid) % 100000, "state": 1, "arg": [], "level": 1, "layer": 1,
                  "round_count": 0, "source": ""} for bid in ids]
        self._fight.push("gs2c_battle_buff_list", {"buff_list": blist})
        self._fight.log(f"[fs] WEEKLY stage buffs pushed: {ids} (point {self._fight.current_point_id})")
