# Infinite Multiverse on the game server: the screens' messages, stage results and pushes.

from typing import Callable, NamedTuple, Optional

from features.roster import potential_toggle
from core import awards
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.multiverse import rules

# The "refused" answer. Only 0 is in the game's error table, so the game shows no message.
REFUSED = 1
# The achievement condition types that count Core Area stars: a fixed stage's stars and the best rotation's.
STAR_ACHIEVEMENTS = {1086, 1126}


# What the mode uses of other features.
class MultiverseServices(NamedTuple):
    stage_routes: dict                   # weekly stage id -> its route (rules.routes())
    eval_star_condition: Callable        # (condition, time, deaths, hits, progress): whether a star is earned
    push_tower_progress: Callable        # sends the fight result screen's data
    push_achievement_progress: Callable  # (condition types): re-checks and sends those achievements
    count_core_stars: Callable           # (stars): the battle pass's Core Area star task
    push_task_list: Callable             # resends every task
    push_task: Callable                  # sends one task's state
    grant_items: Callable                # gives reward items and shows them
    leaderboard: Callable                # (board name): the leaderboard answer


# One player's Infinite Multiverse.
class InfiniteMultiverse:
    # `player` is the connection; `services` is what the mode uses of others.
    def __init__(self, player: Connection, services: MultiverseServices) -> None:
        self._player = player          # the connection this belongs to
        self._services = services      # fights, tasks, rewards and boards
        self._breakdown = None         # the last fight's score breakdown, which the game asks for after it
        self._chosen_stage = None      # the Core Area stage code the game started the fight from

    # Tells `router` which messages are the mode's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_tower_settlement_before", self._on_breakdown)
        router.add("c2gs_week_acty_prepare_epi_stat_reward", self._on_unsupported)
        router.add("c2gs_in_participate_week_acty_pvp", self._on_join)
        router.add("c2gs_change_week_acty_pvp_segment", self._on_change_segment)
        router.add("c2gs_set_week_acty_pvp_formation", self._on_squad)
        router.add("c2gs_week_acty_pvp_epi_reset", self._on_reset_stage)
        router.add("c2gs_get_week_acty_pvp_periods_award", self._on_week_rewards)
        router.add("c2gs_pvp_task_get_reward", self._on_unsupported)
        router.add("c2gs_click_segment_settlement_notify", self._on_seen)
        router.add("c2gs_week_acty_pvp_read", self._on_seen)
        router.add("c2gs_get_week_acty_rank_data", self._on_rank)

    # Pushes

    # Sends both areas, at login and when a new week starts. An error is only logged.
    def push_all(self) -> None:
        if not self._player.account_id:
            return
        try:
            saved = self._current()
            self._player.push("gs2c_week_acty_prepare_war_epi_list", {"prepare_war_epi_list": rules.fixed_rows(saved)})
            self._player.push("gs2c_week_acty_pvp_data", rules.pvp_body(saved))
            self._player.log(f"[gate] pushed Infinite Multiverse data (period {saved['pvp']['period']}, "
                             f"{rules.total_fixed_stars(saved)} Peripheral stars, {rules.period_stars(saved['pvp'])} Core stars)")
        except Exception as error:
            self._player.log(f"[gate] push weekly data failed: {error}")

    # Every weekly task for the full task list.
    def task_entries(self) -> list:
        if not self._player.account_id:
            return []
        return rules.task_entries(self._current())

    # Claims weekly tasks named in the task screen's claim message, which belongs to the task list.
    def claim_tasks(self, task_ids: list) -> None:
        saved = self._current()
        claimed, items = [], []
        for task_id in task_ids:
            error_number, award = rules.claim_task(saved, task_id)
            if error_number == rules.OK:
                claimed.append(task_id)
                items.extend(award)
        if not claimed:
            return
        rules.save(self._player.account_id, saved)
        self._services.grant_items(items, source_system_id=awards.NO_SOURCE)
        self._services.push_task_list()
        for task_id in claimed:
            self._services.push_task(rules.task_entry(saved, rules.TASKS[task_id]))
        self._player.log(f"[gate] weekly tasks claimed: {claimed} -> {items}")

    # Fights

    # A weekly stage starts; `stage_param` is the Core Area stage the game chose it from.
    def stage_started(self, point: dict, stage_param) -> None:
        self._breakdown = None
        self._chosen_stage = (stage_param or None) if point["weekly_kind"] != rules.FIXED_KIND else None

    # A fight ended in the fight server; anything but a weekly stage is ignored. A loss scores 0 and saves nothing.
    def stage_finished(self, point_id: int, win: bool, elapsed_seconds: Optional[float] = None, damage_record: Optional[list] = None, died_hero_count: int = 0,
                       blow_count: int = 0, condition_progress=None, hp_ratio: float = 1.0) -> None:
        point = self._services.stage_routes.get(point_id)
        if not point or not self._player.account_id:
            return
        if not win:
            self._breakdown = rules.fractions({}, False, 0, 0, 0)
            self._player.log(f"[gate] WEEKLY point={point_id} lost -- score 0")
            return
        breakdown = rules.fractions(rules.weights_of(point_id), True, elapsed_seconds or 0, point.get("time_limit"), hp_ratio)
        stars = [position for position, condition in enumerate(point["star_conditions"], 1)
                 if self._services.eval_star_condition(condition, elapsed_seconds, died_hero_count, blow_count,
                                                       condition_progress)]
        account_id = self._player.account_id
        saved = self._current()
        result = rules.record_result(saved, point_id, rules.total(breakdown), stars, stage_code_hint=self._chosen_stage,
                                     elapsed=elapsed_seconds,
                                     potential_of=lambda character: potential_toggle.active_count(account_id, character))
        rules.save(account_id, saved)
        self._services.push_achievement_progress(set(STAR_ACHIEVEMENTS))
        self._breakdown = breakdown
        try:
            self._services.push_tower_progress(point["tower_id"], point_win_result=True, elapsed_time=elapsed_seconds,
                                               damage_record=damage_record, died_hero_count=died_hero_count,
                                               blow_count=blow_count, condition_progress=condition_progress,
                                               week_fraction=breakdown)
        except Exception as error:
            self._player.log(f"[gate] WEEKLY result tower_progress push failed: {error}")
        try:
            self._push_after_win(point, point_id, saved, result)
        except Exception as error:
            self._player.log(f"[gate] WEEKLY row push failed: {error}")
        self._player.log(f"[gate] WEEKLY cleared: point={point_id} score={rules.total(breakdown)} {breakdown} stars={stars} "
                         f"(new {result['new_stars']}, best={result['best']}) elapsed={elapsed_seconds}")

    # Sends the rows a win changed, and the tasks if it earned new stars.
    def _push_after_win(self, point: dict, point_id: int, saved: dict, result: dict) -> None:
        if point["weekly_kind"] == rules.FIXED_KIND:
            for row in rules.FIXED:
                if point_id in (row["epi_id"], row["unlock_epi_id"]):    # the row itself and the one it may unlock
                    self._push_fixed_row(row["epi_id"])
            self._player.push("gs2c_week_acty_pvp_data", rules.pvp_body(saved))
        else:
            self._push_pvp(saved)
            self._services.count_core_stars(rules.best_cycle_stars(saved["pvp"]))
        if result["new_stars"]:
            self._services.push_task_list()

    # Messages

    # The last fight's score breakdown, zeros if there was none.
    def _on_breakdown(self, request: Request) -> None:
        if not self._logged_in(request):
            return
        breakdown = self._breakdown or rules.fractions({}, False, 0, 0, 0)
        self._player.log(f"[gate] {request.name} -> {breakdown}")
        self._player.reply(request, {"errcode": OK, "week_acty_fraction": breakdown})

    # Messages the server refuses: Peripheral star rewards and the turned-off Core Area task rewards.
    def _on_unsupported(self, request: Request) -> None:
        self._act(request, lambda saved, body: REFUSED)

    # Messages that only say a screen was seen.
    def _on_seen(self, request: Request) -> None:
        self._act(request, lambda saved, body: OK)

    # Joins the Core Area once it is unlocked, in the named segment or the starting one.
    def _on_join(self, request: Request) -> None:
        # Saves the choice. Returns the error number.
        def join(saved: dict, body: dict) -> int:
            if not rules.pvp_unlocked(saved):
                return REFUSED
            starting = rules.PVP["segment_server"]["start_segment"]
            segment = body.get("segment") or starting
            saved["pvp"]["segment"] = segment if segment in rules.SEGMENTS else starting
            saved["pvp"]["participated"] = True
            rules.save(self._player.account_id, saved)
            return OK
        self._act(request, join, push_pvp=True)

    # Changes segment after joining.
    def _on_change_segment(self, request: Request) -> None:
        # Saves the segment. Returns the error number.
        def change(saved: dict, body: dict) -> int:
            if body.get("segment") not in rules.SEGMENTS or not saved["pvp"]["participated"]:
                return REFUSED
            saved["pvp"]["segment"] = body["segment"]
            rules.save(self._player.account_id, saved)
            return OK
        self._act(request, change, push_pvp=True)

    # Saves a zone's squad.
    def _on_squad(self, request: Request) -> None:
        self._act(request, lambda saved, body: self._save_if(
            saved, rules.set_formation(saved, body.get("stage"), body.get("buddy_team"))), push_pvp=True)

    # Starts a zone over.
    def _on_reset_stage(self, request: Request) -> None:
        self._act(request, lambda saved, body: self._save_if(saved, rules.reset_stage(saved, body.get("stage"))),
                  push_pvp=True)

    # Claims one weekly star reward, or all of them.
    def _on_week_rewards(self, request: Request) -> None:
        # Gives the rewards. Returns the error number.
        def claim(saved: dict, body: dict) -> int:
            if body.get("star"):
                error_number, items = rules.claim_period_reward(saved, body["star"])
            else:
                error_number, items = rules.claim_all_period_rewards(saved)
            if error_number == rules.OK:
                rules.save(self._player.account_id, saved)
                self._services.grant_items(items, source_system_id=awards.NO_SOURCE)
            return error_number
        self._act(request, claim, push_pvp=True)

    # The mode's own rank screen, filled from the leaderboard of the player's segment.
    def _on_rank(self, request: Request) -> None:
        if not self._logged_in(request):
            return
        segment = self._current()["pvp"]["segment"]
        board = self._services.leaderboard(f"{rules.RANK_NAME}-{segment}")["rank_list"]
        mine = board["my_rank"]
        self._player.reply(request, {"errcode": OK, "rank_list": [self._rank_row(row) for row in board["rank_list"]],
                                     "my_rank": self._rank_row(mine), "total_rank": board["total_rank"],
                                     "segment": segment})

    # Helpers

    # A leaderboard row in this screen's form; its cups are the stars, and no rows are made-up players.
    @staticmethod
    def _rank_row(row: dict) -> dict:
        return {"rank": row["rank"], "value": row["value"], "snapinfo": row["snapinfo"], "cup_num": row["value"],
                "is_robot": False}

    # Answers "refused" before login. Returns whether the player is logged in.
    def _logged_in(self, request: Request) -> bool:
        if self._player.account_id:
            return True
        self._player.reply(request, {"errcode": REFUSED})
        return False

    # Runs `action(saved, body)`, which returns an error number, on the current week's save.
    # On success `push_pvp` resends the Core Area, before the answer.
    def _act(self, request: Request, action: Callable, push_pvp: bool = False) -> None:
        if not self._logged_in(request):
            return
        body = request.body or {}
        saved = self._current()
        error_number = action(saved, body)
        self._player.log(f"[gate] {request.name} {body} -> errcode {error_number}")
        if error_number == OK and push_pvp:
            self._push_pvp(saved)
        self._player.reply(request, {"errcode": error_number})

    # Saves if the change happened. Returns the error number.
    def _save_if(self, saved: dict, changed: bool) -> int:
        if not changed:
            return REFUSED
        rules.save(self._player.account_id, saved)
        return OK

    # The account's save with the current week started.
    def _current(self) -> dict:
        saved = rules.load(self._player.account_id)
        if rules.ensure_period(saved):
            rules.save(self._player.account_id, saved)
        return saved

    # Sends one Peripheral Area row.
    def _push_fixed_row(self, epi_id: int) -> None:
        saved = self._current()
        row = rules.FIXED_BY_EPI.get(epi_id)
        if row is not None:
            self._player.push("gs2c_update_week_acty_prepare_war_epi", {"prepare_war_epi_data": rules.fixed_row(saved, row)})

    # Sends the Core Area; `saved` is loaded if not given.
    def _push_pvp(self, saved: Optional[dict] = None) -> None:
        saved = saved or self._current()
        self._player.push("gs2c_update_week_acty_pvp_data", rules.pvp_body(saved))
