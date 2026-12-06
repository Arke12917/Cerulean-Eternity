# Material stages on the game server: the stage list, fight results and sweeping.

from typing import Callable, NamedTuple, Optional

from features.seer_level import seer
import state_store
from core.confirm import OK, confirming
from core.connection import Connection
from core.router import Request, Router
from features.material_stages import data, rules

REFUSED = 1    # the "refused" answer; only 0 is in the game's error table, so the game shows no message for it
DEATH_SCREEN = [-1, 0]    # the result screen's "died" value that strikes through the no-death star during the fight
SWEEP_SQUAD_SIZE = 3      # the squad shown after a sweep when no saved team has members: the first characters owned


# What material stages need from the rest of the server.
class MaterialServices(NamedTuple):
    current_stage: Callable       # () -> the stage the connection is playing
    fight_costs: dict             # stage -> its entry costs; "cost" is (item, stamina)
    exp_per_stamina: int          # Seer experience per point of stamina spent
    grant_exp: Callable           # (stamina, times) gives that Seer experience
    grant_items: Callable         # gives items
    push_progress: Callable       # sends a fight's result screen
    meets_star: Callable          # whether a fight met a star goal
    count_stamina: Callable       # (stage, times) counts stamina spent for the battle pass
    count_clears: Callable        # (stage entry, times) counts clears for achievements
    current_team: Callable        # () -> the squad this connection fights with, or the last one
    team_view: Callable           # (team) -> the squad as a fight shows it


# One player's material stages.
class MaterialStages:
    # `player` is the connection; `services` reaches fights, items and experience.
    def __init__(self, player: Connection, services: MaterialServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server
        self.drop_id = None          # the drop table picked when the current stage was started
        self.result_awards: list = []      # the rewards the last result screen lists

    # Tells `router` which messages are material stages', so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_material_episode_sweep", self._on_sweep)
        router.add("c2gs_click_new_material_epi", confirming(self._player, lambda body: None))    # a "new" mark

    # Pushes

    # Sends every stage and its stars. An error is only logged.
    def push_list(self) -> None:
        try:
            listed = [rules.stage_entry(self._player.account_id, entry["id"], entry["episode_id"])
                      for entry in data.CATALOG]
            self._player.push("gs2c_new_material_epi_list", {"new_material_epi_list": listed})
            starred = sum(1 for entry in listed if any(star["is_finish"] for star in entry["condition_list"]))
            locked = sum(1 for entry in listed if entry["is_lock"])
            self._player.log(f"[gate] pushed gs2c_new_material_epi_list ({len(listed)} stages, "
                             f"{locked} locked, {starred} with earned stars)")
        except Exception as error:
            self._player.log(f"[gate] push new_material_epi_list failed: {error}")

    # Fight results, called by the fight server

    # Pays a finished fight's experience and rewards, sends the result screen and records stars if won.
    def finish(self, stage: int, elapsed_time: float, damage_record: Optional[list] = None, died_hero_count: int = 0,
               won: bool = True) -> None:
        if stage != self._services.current_stage() or stage not in data.STAGES:
            self._player.log(f"[gate] material stage result skipped -- point_id={stage} doesn't match "
                             f"current session state (current_point_id={self._services.current_stage()})")
            return
        self._services.grant_exp((self._cost(stage) or [0, 0])[1])
        self.result_awards = self._award_list(stage) if won else []
        self._services.push_progress(data.STAGES[stage]["tower_id"], elapsed_time=elapsed_time,
                                     damage_record=damage_record, died_hero_count=died_hero_count)
        self._grant(self.result_awards)
        self._player.log(f"[gate] pushed gs2c_tower_progress MATERIAL result (direct in-process push) "
                         f"point_id={stage} elapsed_time={elapsed_time:.1f} died_hero_count={died_hero_count}")
        if won:
            self._record_stars(stage, elapsed_time, died_hero_count)

    # Strikes through the no-death star on screen when a character falls during the fight.
    def hero_died(self, stage: int) -> None:
        if stage != self._services.current_stage() or stage not in data.STAGES:
            return
        self._services.push_progress(data.STAGES[stage]["tower_id"], override_died_arg=list(DEATH_SCREEN))
        self._player.log(f"[gate] pushed gs2c_tower_progress MATERIAL death-fail (live HUD strike-through) "
                         f"point_id={stage}")

    # Helpers

    # A stage's (item, stamina) entry cost, or None.
    def _cost(self, stage: int):
        return (self._services.fight_costs.get(int(stage or 0)) or {}).get("cost")

    # The Seer experience a stage's fights give.
    def _experience(self, stage: int, times: int = 1) -> int:
        cost = self._cost(stage)
        return int(cost[1]) * max(1, int(times)) * self._services.exp_per_stamina if cost else 0

    # A won fight's rewards: its drops, the first-clear reward if due and the experience.
    def _award_list(self, stage: int) -> list:
        awards = rules.roll_drops(rules.drop_table(stage, self.drop_id))
        if rules.first_clear_due(self._player.account_id, stage):
            awards = awards + list((data.STAGES.get(stage) or {}).get("first_clear_rewards", []))
        experience = self._experience(stage)
        if experience:
            awards = awards + [{"id": seer.EXP_ITEM, "count": experience}]
        return awards

    # Gives the listed items, leaving out experience, which is paid separately.
    def _grant(self, awards: list) -> None:
        items = [(int(award["id"]), int(award["count"])) for award in awards or [] if award["id"] != seer.EXP_ITEM]
        if not items or not self._player.account_id:
            return
        self._services.grant_items(items, popup=False)
        self._player.log(f"[gate] material stage rewards granted: {items}")

    # Saves the stars a won fight met, counts the clear and sends the stage.
    def _record_stars(self, stage: int, elapsed_time: float, died_hero_count: int = 0) -> None:
        entry = data.ID_BY_STAGE.get(stage)
        goals = (data.STAGES.get(stage) or {}).get("star_conditions", [])
        if entry is None or not goals:
            return
        met = [number for number, goal in enumerate(goals, 1)
               if self._services.meets_star(goal, elapsed_time, died_hero_count)]
        if self._player.account_id:
            state_store.mark_material_point_progress(self._player.account_id, entry, met)
            self._services.count_clears(entry, 1)
        for number, listed_stage in [(entry, stage)] + rules.stages_opened_by(stage):    # the stage, then the ones it opens
            self._push_stage(number, listed_stage)

    # Sends one stage's entry. An error is only logged.
    def _push_stage(self, entry: int, stage: int) -> None:
        shown = rules.stage_entry(self._player.account_id, entry, stage)
        try:
            self._player.push("gs2c_new_material_epi_data", {"new_material_epi_data": shown})
            self._player.log(f"[gate] pushed gs2c_new_material_epi_data material_id={entry} lock={shown['is_lock']} "
                             f"sweep={shown['can_sweep']} condition_list={shown['condition_list']}")
        except Exception as error:
            self._player.log(f"[gate] push new_material_epi_data failed: {error}")

    # Sweeping

    # The squad shown after a sweep: the current one, else any saved team with members, else the first characters.
    def _sweep_team(self) -> dict:
        team = self._services.current_team()
        if not (team and team.get("buddys")):
            try:
                saved = state_store.load_profile(self._player.account_id).get("fight_teams") or {}
                team = next((saved_team for saved_team in saved.values() if saved_team.get("buddys")), None)
            except Exception:
                team = None
        if not (team and team.get("buddys")):
            try:
                owned = list(state_store.list_owned_buddy_ids(self._player.account_id))[:SWEEP_SQUAD_SIZE]
                if owned:
                    team = {"id": 0, "main_pos": 1, "buddys": [{"buddy_type": 1, "buddy_id": character, "pos": spot}
                                                               for spot, character in enumerate(owned, 1)]}
            except Exception:
                team = None
        return team

    # Clears a stage several times at once: pays its drops and experience and counts the clears.
    # A stage that has not got all its stars is refused (the game greys the button, so this only stops a stale screen).
    def _on_sweep(self, request: Request) -> None:
        body = request.body
        requested = body.get("episode_id") if body else None
        try:
            times = max(1, int(body.get("multi") or 1))
        except (TypeError, ValueError):
            times = 1
        entry = data.ID_BY_STAGE.get(rules.sweep_stage(requested, self._services.fight_costs))
        if entry is None or not rules.can_sweep(self._player.account_id, entry):
            self._player.log(f"[gate] {request.name} REFUSED episode_id={requested}: not all stars earned yet")
            self._player.reply(request, {"errcode": REFUSED, "award_list": [], "battle_buddy_data": []})
            return
        awards = rules.roll_drops(rules.drop_table(requested, body.get("drop_id")), times)
        self._grant(awards)
        stage = rules.sweep_stage(requested, self._services.fight_costs)
        self._services.count_stamina(stage, times)
        self._services.count_clears(data.ID_BY_STAGE.get(stage), times)
        experience = self._experience(stage, times)
        if experience:
            self._services.grant_exp(self._cost(stage)[1], times)
            awards = list(awards) + [{"id": seer.EXP_ITEM, "count": experience}]
        squad = self._services.team_view(self._sweep_team())
        self._player.reply(request, {"errcode": OK, "award_list": awards, "battle_buddy_data": squad})
        self._player.log(f"[gate] {request.name} episode_id={requested} multi={times} drop_id={body.get('drop_id')} "
                         f"-> {len(awards)} reward type(s), {len(squad)} squad member(s)")
