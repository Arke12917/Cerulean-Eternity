# Brute Force on the game server: picking handicaps, runs floor by floor, their records and resuming a run.

from typing import Callable, NamedTuple, Optional

from features.roster import potential_toggle
import state_store
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from core import event_tasks, run_quit
from features.brute_force import data, rules


# What the endless mode needs from the rest of the server.
class BruteForceServices(NamedTuple):
    current_stage: Callable     # () -> the stage the connection is playing
    team: Callable              # () -> the squad as the fight shows it
    team_leader: Callable       # () -> the squad leader's position
    tower_uuid: Callable        # () -> the number identifying this connection's tower
    push_progress: Callable     # sends a fight's result screen
    push_task_list: Callable    # sends every task
    resume_stage: Callable      # (stage) makes a resumed run the connection's current stage and squad


# One player's Brute Force.
class BruteForce:
    # `player` is the connection; `services` reaches the fight, squad and tasks.
    def __init__(self, player: Connection, services: BruteForceServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server
        self.selected: dict = {}           # tier -> the handicaps picked for it, which the fight server applies
        self.coeff = data.BASE_COEFFICIENT    # the score coefficient of the last handicaps picked
        self.score = 0               # the current run's total score
        self.fight_time = 0          # the current run's total fight time in seconds
        self.floor = 1               # the floor being played, from 1
        self.cleared_floors = 0      # floors cleared in the current run

    # Tells `router` which messages are the mode's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_infinite_selected_entry_save", self._on_pick_handicaps)

    # Starting, leaving and resuming

    # Starts a run on floor 1, dropping any unfinished one, and fixes the potential limits for it.
    def start(self) -> None:
        self.floor, self.cleared_floors, self.fight_time, self.score = 1, 0, 0, 0
        account_id = self._player.account_id
        if account_id:
            state_store.clear_infinite_active_run(account_id)
            state_store.set_infinite_pot(account_id, potential_toggle.limits(account_id))

    # Resends the tower when the player leaves mid-run, so that the run can be resumed.
    def keep_on_quit(self) -> None:
        run_quit.resend_tower(self._player, self._services, data.STAGES, "INFINITE", f", resume floor {self.floor}")

    # At login, brings back an unfinished run so the game offers to continue it. A run on a missing tier is dropped.
    def restore_run(self) -> None:
        account_id = self._player.account_id
        if not account_id:
            return
        saved = state_store.get_infinite_active_run(account_id)
        if not saved:
            return
        if state_store.get_infinite_pot(account_id) is None:    # runs saved before limits were kept
            state_store.set_infinite_pot(account_id, potential_toggle.limits(account_id))
        tier = int(saved["tier_id"])
        stage = data.STAGE_BY_TIER.get(tier)
        if stage is None or stage not in data.STAGES:
            self._player.log(f"[gate] infinite_active_run tier {tier} -> no episode mapping; clearing stale run")
            state_store.clear_infinite_active_run(account_id)
            return
        self._services.resume_stage(stage)
        self.floor = int(saved["floor_idx"])
        self.cleared_floors = max(0, int(saved["floor_idx"]) - 1)
        self.score, self.fight_time = int(saved["cum_score"]), int(saved["cum_time"])
        self.coeff = float(saved["coeff"])
        entry_ids = list(saved.get("entry_ids") or [])
        if entry_ids:
            self._select(tier, None, [{"entry_id": entry_id} for entry_id in entry_ids], entry_ids)
        try:
            self._services.push_progress(data.STAGES[stage]["tower_id"])
            self._player.log(f"[gate] restored infinite_active_run: tier {tier} episode {stage} floor {self.floor} "
                             f"score {self.score} -> pushed gs2c_tower_progress (check_fight_progress will offer "
                             "Continue)")
        except Exception as error:
            self._player.log(f"[gate] infinite_active_run restore push failed: {error}")

    # The run as it goes

    # A floor was cleared, as the fight server reports: scores it, sends the progress and saves the records.
    def floor_progress(self, floor_idx: int, fight_time: int, floor_kills: int = 0, floor_seconds: float = 0.0,
                       run_end: bool = False) -> None:
        stage = self._services.current_stage()
        if stage not in data.STAGES:
            self._player.log(f"[gate] push_infinite_progress skipped -- current_point_id={stage} is not an endless "
                             "session")
            return
        gained = rules.floor_score(floor_kills, floor_seconds, self.coeff)
        self.score = int(self.score) + gained
        self.cleared_floors = int(floor_idx)
        self.floor = min(int(floor_idx) + 1, len(data.STAGES[stage]["floors"]))
        self.fight_time = int(fight_time)
        self._services.push_progress(data.STAGES[stage]["tower_id"])
        self._player.log(f"[gate] pushed gs2c_tower_progress INFINITE progress floor_idx={floor_idx} "
                         f"fight_time={fight_time} floor_kills={floor_kills} floor_seconds={floor_seconds:.0f} "
                         f"floor_score=+{gained} cum_score={self.score} coeff={self.coeff} run_end={run_end}")
        tier = data.TIER_BY_STAGE.get(stage)
        if self._player.account_id and tier is not None:
            try:
                self._save_floor(tier, run_end)
                self.push_list()
                self._services.push_task_list()
                self._player.log(f"[gate] INFINITE persisted tier {tier} score={self.score} (floor {floor_idx}, "
                                 f"run_end={run_end}); re-pushed 807 + task_list")
            except Exception as error:
                self._player.log(f"[gate] INFINITE score persistence failed: {error}")

    # Saves the tier's score and squad, and the run to resume from, or forgets it if the run ended.
    def _save_floor(self, tier: int, run_end: bool) -> None:
        account_id = self._player.account_id
        limits = potential_toggle.run_limits(account_id)
        squad = [dict(member, pot=potential_toggle.active_count(account_id, member["buddy_id"], limits))
                 for member in self._services.team()]
        state_store.mark_infinite_score(account_id, tier, self.score, fight_time=self.fight_time, coeff=self.coeff,
                                        buddys=squad)
        if run_end:
            state_store.clear_infinite_active_run(account_id)
        else:
            picked = self.selected.get(tier) or {}
            state_store.set_infinite_active_run(account_id, tier, floor_idx=self.floor, cum_score=self.score,
                                                cum_time=self.fight_time, coeff=self.coeff,
                                                entry_ids=picked.get("entry_ids") or [])

    # The run's totals as the result screen shows them, counted up to the last cleared floor.
    def progress_summary(self) -> dict:
        floor = max(1, int(self.cleared_floors or 0))
        return {"score": int(self.score or 0), "fight_time": int(self.fight_time or 0), "coeff": float(self.coeff),
                "buddys": self._services.team(), "main_pos": self._services.team_leader(), "floor_idx": floor}

    # The floor the result screen shows.
    def shown_floor(self) -> int:
        return max(1, int(self.cleared_floors or 0))

    # The tower of the tier being played.
    def tower_info(self, tower_id: int) -> dict:
        return rules.tower(self._services.current_stage(), tower_id, self.floor, self._services.tower_uuid() or 1)

    # Screens and tasks

    # Sends every tier with its best score and every handicap. An error is only logged.
    def push_list(self) -> None:
        try:
            account_id = self._player.account_id
            scores = state_store.get_infinite_scores(account_id) if account_id else {}
            tiers = rules.tier_list(scores)
            self._player.push("gs2c_infinite_tower_list", {"infinite_list": tiers, "reward_bit": 0, "end_time": 0,
                                                           "entry_list": list(data.ENTRY_IDS)})
            self._player.log(f"[gate] pushed gs2c_infinite_tower_list ({len(tiers)} tiers unlocked, "
                             f"{len(data.ENTRY_IDS)} run-modifiers unlocked, "
                             f"persisted scores={ {t['id']: t['score'] for t in tiers if t['score']} })")
        except Exception as error:
            self._player.log(f"[gate] push infinite_tower_list failed: {error}")

    # The score tasks as the game's task list shows them.
    def task_entries(self) -> list:
        return rules.task_entries(self._player.account_id)

    # Claims the requested score tasks that are reached and pays their items. Returns ({item: total}, ids claimed).
    def claim_score_tasks(self, task_ids: list) -> tuple[dict, list]:
        account_id = self._player.account_id
        return rules.claim_score_tasks(account_id, task_ids,
                                       lambda item, count: event_tasks.add_to_account(state_store, account_id, item, count))

    # Handicaps

    # Keeps the handicaps picked for a tier, with their buffs.
    def _select(self, tier: Optional[int], option: Optional[int], entries: list, entry_ids: list) -> tuple[list, list]:
        skills, battle = rules.buffs_for(entry_ids)
        self.selected[tier] = {"option_id": option, "entries": entries, "entry_ids": entry_ids, "buff_ids": skills,
                               "battle_buff_ids": battle}
        return skills, battle

    # Saves the player's picked handicaps and their score coefficient.
    def _on_pick_handicaps(self, request: Request) -> None:
        body = request.body or {}
        tier, option = body.get("infinite_id"), body.get("option_id")
        entries = body.get("entry_list") or []
        entry_ids = [entry.get("entry_id") for entry in entries if entry.get("entry_id")]
        skills, battle = self._select(tier, option, entries, entry_ids)
        self.coeff = rules.coefficient(entry_ids)
        self._player.log(f"[gate] {request.name} infinite_id={tier} option_id={option} "
                         f"entries={[(e.get('group_id'), e.get('entry_id')) for e in entries]} "
                         f"-> coeff={self.coeff} magic_buff_ids={skills} battle_buff_ids={battle}")
        self._player.reply(request, {"errcode": OK})
