# The scene state machine of the new-account prologue: five floors the client walks through by itself, each with a preset team.

from typing import TYPE_CHECKING
from features.new_player_intro import prologue
from features.stage_machines import side_story_machine

if TYPE_CHECKING:
    from fighted import Session as FightSession


# The side-story machine without doors of its own, with a preset team on each floor.
# The prologue's client changes floors itself, so the machine only follows the floor and fits the team to it.
class PrologueMachine(side_story_machine.SideStoryMachine):
    # `fight` is the fight session and `point_id` the prologue's stage id; the stage's floors come from the prologue's own data.
    def __init__(self, fight: "FightSession", point_id: int) -> None:
        super().__init__(fight, point_id, stage=prologue.stage())

    # Writes a log line marked as the prologue's, so its lines tell apart from a side story's.
    def log(self, msg: str) -> None:
        self._fight.log(f"[prologue] {msg}")

    # The prologue has no doors to make, because the client changes floors itself.
    def _open_exits(self, fl, room, key) -> None:
        return None

    # A door crossing is ignored: answers whether the area is a door, and that it was handled when it is.
    def on_judge_tp(self, area_key) -> bool:
        if not (isinstance(area_key, str) and side_story_machine.TP_AREA.match(area_key)):
            return False
        self.log(f"judge_tp {area_key}: ignored (the client changes floors itself)")
        return True

    # The client moved to a room; when that is another floor, the floor's preset team is made and the floor is saved.
    def on_tp_next_room(self, body: dict, by_map: bool = False) -> None:
        fight = self._fight
        before = fight.current_floor_id
        super().on_tp_next_room(body, by_map=by_map)
        if fight.current_floor_id == before:
            return
        floor_idx = body.get("floor_idx")
        fight._story_floor_num = floor_idx
        fight.fight_team = prologue.team(floor_idx)
        fight._team_pushed_by_gate = False
        fight.squad._push_create_battle_team()
        if fight.account_id:
            prologue.mark_floor(fight.account_id, floor_idx)
        self.log(f"floor {floor_idx}: preset team {[b['buddy_id'] for b in fight.fight_team['buddys']]}")

    # The floor's fight ended: records the room as cleared when it was won, and answers the client either way.
    def on_fight_end(self, body: dict) -> None:
        fight = self._fight
        args = self.unpack_args(body)
        won = not (args and args[0] is False)
        if won:
            _, _, key = self._cur()
            fight.fight_end_seen = True
            self.cleared.add(key)
        fight.push("gs2c_fight_end", {"is_win": won})
        self.log(f"floor {self._floor_number()} fight_end: {'cleared' if won else 'LOST'}")

    # The number of the floor the player is on, or a question mark when the prologue has no such floor.
    def _floor_number(self):
        fl = self._floor(self._fight.current_floor_id)
        return fl["floor_idx"] if fl else "?"
