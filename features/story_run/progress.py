# The tower progress and result screen on the game server.

from typing import Callable, NamedTuple, Optional

from features.new_player_intro import prologue
from features.story_data import storychap
from core.connection import Connection
from features.story_run import progress_rules as rules
from features.story_run.history import RunHistory
from features.story_run.state import CurrentRun


# What the screen needs from the rest of the server. Most results come from the stage's own feature.
# Stage tables are (kind, table) pairs; a stage's star goals come from the first table listing it.
class ProgressServices(NamedTuple):
    stage_tables: Callable[[], list]    # () -> the stage tables
    battle_squad: Callable        # () -> the squad as battle screens show it
    revives: Callable             # () -> how many revives the fight has had
    material_awards: Callable     # () -> the material stage's last rewards
    stellar_awards: Callable      # (stage) -> the Stellar Resonance stage's rewards
    trial_awards: Callable        # () -> the Trial of Prophecy's last rewards
    hard_mode_awards: Callable    # () -> hard mode's last rewards
    joint_awards: Callable        # () -> the last co-op boss rewards
    tome_run: Callable            # () -> the Tome of Fate run: its floor, quick clear flag and rewards
    endless: Callable             # () -> the endless run's (shown floor, progress summary)


# What a fight reports to the screen. Everything is empty when the screen is not a result.
class FightReport(NamedTuple):
    elapsed_time: Optional[float] = None         # how long the fight took, in seconds
    damage_record: Optional[list] = None         # damage per character
    died_hero_count: int = 0                     # characters that fell
    override_died_arg: Optional[list] = None     # numbers shown for the fallen characters goal instead
    point_win_result: bool = False               # a won stage
    blow_count: int = 0                          # hits taken
    condition_progress: Optional[dict] = None    # progress of the stage's other goals
    week_fraction: Optional[dict] = None         # a weekly boss's score parts


# One player's progress screen.
class ProgressScreen:
    # `player` is the connection, `run` what it is playing and `history` the story tables. `numbers` names chapters.
    def __init__(self, player: Connection, run: CurrentRun, history: RunHistory, numbers: rules.ChapterNumbers,
                 services: ProgressServices) -> None:
        self._player = player        # the connection this belongs to
        self._run = run              # the run being played
        self._history = history      # for the story tables
        self._numbers = numbers      # chapter numbers
        self._services = services    # the stage features
        self._left_chapter = 0       # while leaving a side chapter, its chapter number

    # Sends the screen for the tower `tower_id`, as a result when the fight's numbers are given.
    def push(self, tower_id: int, elapsed_time: Optional[float] = None, damage_record: Optional[list] = None,
             died_hero_count: int = 0, override_died_arg: Optional[list] = None, point_win_result: bool = False,
             blow_count: int = 0, condition_progress: Optional[dict] = None,
             week_fraction: Optional[dict] = None) -> None:
        report = FightReport(elapsed_time, damage_record, died_hero_count, override_died_arg, point_win_result,
                             blow_count, condition_progress, week_fraction)
        seen = rules.view(self._run, self._services.stage_tables(), self._history.tables,
                          (prologue.POINT_ID, self._intro_row()))
        if seen is None:
            self.push_cleared()
            return
        try:
            self._player.push("gs2c_tower_progress", self._body(tower_id, seen, report))
            self._player.log(f"[gate] pushed gs2c_tower_progress tower_id={tower_id} node_id={seen.node} "
                             f"elapsed_time={elapsed_time}")
        except Exception as error:
            self._player.log(f"[gate] push tower_progress failed: {error}")

    # The new player intro's route, only needed while it is played.
    def _intro_row(self) -> dict:
        return prologue.route() if self._run.point_id == prologue.POINT_ID else {}

    # The screen's body.
    def _body(self, tower_id: int, seen: rules.RunView, report: FightReport) -> dict:
        material_result = rules.MATERIAL in seen.kinds and report.elapsed_time is not None
        tome = self._services.tome_run()
        tasks = rules.star_tasks(seen.row.get("star_conditions", []), report.elapsed_time, report.died_hero_count,
                                 report.blow_count, report.condition_progress, report.override_died_arg)
        body = rules.body(tower_id, seen, self._run.challenge_type, self._numbers,
                          rules.floor_number(seen, self._run, self._history.tables, tome.floor),
                          bool(material_result or report.point_win_result), tasks)
        body["award_list"] = self._awards(seen, report, material_result)
        body["revive_cnt"] = self._services.revives()
        if seen.kinds & rules.SQUAD_KINDS:
            body["battle_buddy_data"] = self._services.battle_squad()
        quick = rules.TOME in seen.kinds and bool(tome.quick)
        if report.elapsed_time is not None and (seen.kinds & rules.TIMED_KINDS or quick):
            body["fight_time"] = int(round(report.elapsed_time))
            body["damage_record"] = report.damage_record or []
        if rules.WEEKLY in seen.kinds and report.week_fraction:
            body["week_acty_fraction"] = dict(report.week_fraction)
        if rules.ENDLESS in seen.kinds:
            body["floor_id"], body["infinite_progress"] = self._services.endless()
        return body

    # The rewards shown on a result screen, from the stage's own feature.
    def _awards(self, seen: rules.RunView, report: FightReport, material_result: bool) -> list:
        if material_result:
            return list(self._services.material_awards())
        if not report.point_win_result:
            return []
        if rules.STELLAR in seen.kinds:
            return self._services.stellar_awards(seen.point)
        if rules.TRIAL in seen.kinds:
            return list(self._services.trial_awards())
        if rules.INDEPENDENT in seen.kinds and seen.row.get("hardmode"):
            return list(self._services.hard_mode_awards())
        tome = self._services.tome_run()
        if rules.TOME in seen.kinds and tome.quick:
            return list(tome.quick_awards or [])
        if rules.BOSS in seen.kinds and seen.row.get("joint"):
            return list(self._services.joint_awards() or [])
        return []

    # The fight server reports an EX stage's clear time: sends its result if it is the stage being played.
    def push_ex_result(self, stage: int, elapsed_time: float) -> None:
        table = dict(self._services.stage_tables())[rules.EX]
        if stage != self._run.point_id or stage not in table:
            self._player.log(f"[gate] EX result skipped -- stage {stage} is not the one being played "
                             f"({self._run.point_id})")
            return
        self.push(table[stage]["tower_id"], elapsed_time=elapsed_time)
        self._player.log(f"[gate] pushed gs2c_tower_progress EX result stage={stage} "
                         f"elapsed_time={elapsed_time:.1f}")

    # Sends the screen for nothing being played. An error is only logged.
    def push_cleared(self) -> None:
        try:
            self._player.push("gs2c_tower_progress",
                              rules.cleared(self._run.challenge_type, self._left_chapter))
            self._player.log("[gate] pushed CLEARED gs2c_tower_progress (no active session)")
        except Exception as error:
            self._player.log(f"[gate] push cleared tower_progress failed: {error}")

    # Ends the run being played and sends the cleared screen, which names the side chapter just left.
    def leave(self) -> None:
        side = self._run.side_active and self._run.node_id in storychap.NODES
        point = storychap.NODES[self._run.node_id]["point_id"] if side else None
        self._left_chapter = storychap.CHAPTER_ID_OF_POINT.get(point) or 0 if side else 0
        self._run.end()
        self.push_cleared()
        self._left_chapter = 0
        self._player.log("[gate] pushed cleared gs2c_tower_progress (direct in-process push)")
