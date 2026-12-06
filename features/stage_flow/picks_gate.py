# Picking a stage on the game server: sets up the run being played and answers with its tower.

from typing import Callable, NamedTuple, Optional

from features.story_data import sidestory
import state_store
from features.story_data import storychap
from core.connection import Connection
from core.router import Request, Router
from core.results import OK
from features.stage_flow.story_nodes_gate import SIDE_RUN
from features.story_run.history import RunHistory
from features.story_run.state import STORY_RUN, CurrentRun

CHAPTER_PICK = 10    # the challenge type the game sends when a side chapter, chapter 2 or chapter 3 stage is picked


# What picking a stage needs from the rest of the server.
class PickServices(NamedTuple):
    count_borrow: Callable          # (squad) counts a borrowed friend's character
    count_stamina: Callable         # (stage) counts the stage's stamina
    count_story_stamina: Callable   # (story stage) counts the story stage's stamina
    # () -> (stage table, hook or None) pairs for stages outside the chapters, tried in order.
    # A hook sets up the stage's own feature from (stage, row, message fields).
    # It may return an error code, which refuses the pick.
    kinds: Callable
    forget_minesweeper: Callable    # () drops any unfinished Minesweeper battle


# One player's stage picks.
class StagePicks:
    # `player` is the connection, `run` what it is playing and `history` the chapter runs and story tables.
    # `routes` holds each chapter's tower and trial stage, and `ch1_first` the chapter 1 stage used for unknown ones.
    def __init__(self, player: Connection, run: CurrentRun, history: RunHistory, routes: dict, ch1_first: int,
                 services: PickServices) -> None:
        self._player = player          # the connection these belong to
        self._run = run                # the run being played
        self._history = history        # the chapter runs and story tables
        self._routes = routes          # each chapter's numbers
        self._ch1_first = ch1_first    # chapter 1's first stage
        self._services = services      # the rest of the server

    # Tells `router` which message picks a stage.
    def register(self, router: Router) -> None:
        router.add("c2gs_challenge_episode", self._on_pick)

    # Sends the answer with the tower to open.
    def _answer(self, request: Request, tower: int) -> None:
        self._player.reply(request, {"errcode": OK, "tower_id": tower})

    # Uses the picked squad; one with characters is also saved as the last squad.
    def _use_squad(self, squad: Optional[dict]) -> None:
        self._run.team = squad
        self._services.count_borrow(squad)
        if not (squad and squad.get("buddys")):
            return
        self._run.last_team = squad
        try:
            state_store.update_profile(self._player.account_id, last_fight_team=squad)
        except Exception as error:
            self._player.log(f"[gate] persist last_fight_team failed: {error}")

    # After a chapter 3 retry, picking the same stage restarts at the later stage the run had reached.
    def _retried(self, stage: Optional[int]) -> Optional[int]:
        target, self._run.ch3_retry_target = self._run.ch3_retry_target, None
        stages = self._history.tables.ch3.nodes
        if target is not None and stage in stages and target in stages and target > stage:
            self._player.log(f"[gate] retry of chapter 3 stage {stage}: the run had reached {target}; starting there")
            return target
        return stage

    # Records the pick: counts stamina and saves the run to resume, backtracking in chapters 1 to 3.
    # Then clears the last run's chapter and trial settings.
    def _start(self, request: Request) -> tuple:
        body = request.body
        self._use_squad(body.get("fight_team"))
        stage, point = body.get("node_id"), body.get("point_id")
        self._services.count_stamina(point)
        self._services.count_story_stamina(stage)
        stage = self._retried(stage)
        self._run.challenge_type = body.get("type", STORY_RUN)
        self._history.record_pick(self._run.challenge_type, stage, point)
        self._run.ch2_retry_stage = stage
        self._run.trial_point_id = None
        self._run.trial_floor = None
        self._run.ch2_active = False
        self._run.ch3_active = False
        self._run.side_active = False
        return stage, point

    # Picks a stage: a side chapter or chapter 2 or 3 story stage, a stage outside the chapters, or chapter 1.
    def _on_pick(self, request: Request) -> None:
        stage, point = self._start(request)
        self._player.log(f"[gate] c2gs_challenge_episode type={request.body.get('type')} stage={point} "
                         f"story stage={stage} squad={self._run.team}")
        if request.body.get("type", STORY_RUN) == CHAPTER_PICK and self._pick_chapter(request, stage):
            return
        for table, hook in self._services.kinds():
            if point in table:
                self._pick_stage(request, point, table[point], hook)
                return
        self._pick_chapter1(request, stage)

    # Picks a side chapter, chapter 2 or chapter 3 story stage. Returns False for other stages.
    def _pick_chapter(self, request: Request, stage: Optional[int]) -> bool:
        if stage in storychap.NODES:
            self._pick_side(request, stage)
            return True
        for scope in ("ch2", "ch3"):
            nodes = self._history.tables.chapter(scope).nodes
            if stage in nodes:
                self._enter_chapter(scope, stage, nodes[stage])
                self._answer(request, self._routes[scope].tower)
                return True
        return False

    # Sets up a chapter 2 or 3 run.
    def _enter_chapter(self, scope: str, stage: int, row: dict) -> None:
        if scope == "ch2":
            self._run.ch2_active = True
            self._run.ch2_first_enter = True
        else:
            self._run.ch3_active = True
        self._run.point_id = None
        self._run.node_id = stage
        self._run.trial_point_id = self._routes[scope].trial_stage or None
        self._run.trial_floor = row.get("floor_idx")

    # The squad a side chapter floor requires, which replaces the picked one if they differ.
    def _side_squad(self, row: dict) -> None:
        squad = storychap.correct_fight_team(row["point_id"], row["floor_idx"], self._run.team)
        if squad is not self._run.team:
            self._player.log(f"[gate] side chapter squad for floor {row['floor_idx']}: {self._run.team} -> {squad}")
            self._run.use_team(squad)

    # Picks a side chapter story stage, which starts fresh.
    def _pick_side(self, request: Request, stage: int) -> None:
        row = storychap.NODES[stage]
        self._side_squad(row)
        run, account_id = self._run, self._player.account_id
        run.side_active = True
        run.point_id = row["point_id"]
        run.node_id = stage
        run.trial_point_id = row["point_id"]
        run.trial_floor = row["floor_idx"]
        dropped = storychap.reset_persisted(account_id, stage) if account_id else 0
        if account_id:
            state_store.set_active_run(account_id, SIDE_RUN, "point", row["point_id"], stage)
        self._player.log(f"[gate] side chapter stage {stage} ({row['tag']}): fresh entry, dropped {dropped} saved "
                         "room state entries")
        self._answer(request, storychap.CHAPTERS[row["point_id"]]["tower_id"])

    # Picks a stage outside the chapters, letting its own feature set it up or refuse it.
    def _pick_stage(self, request: Request, stage: int, row: dict, hook: Optional[Callable]) -> None:
        self._run.enter_point(stage)
        error = hook(stage, row, request.body) if hook else None
        if error:
            self._player.reply(request, {"errcode": error})
            return
        self._answer(request, row["tower_id"])

    # Sets up a side stage or experience stage: keeps the pick's extra values for its battle, and starts a side stage afresh.
    # Any unfinished Minesweeper battle is dropped.
    def start_independent(self, stage: int, row: dict, body: dict) -> None:
        self._run.battle_args = list(body.get("args") or [])
        if row.get("sidestory") and self._player.account_id:
            dropped = sidestory.reset_persisted(self._player.account_id, stage)
            self._player.log(f"[gate] side-story stage {stage}: attempt start, dropped {dropped} saved room state "
                             "entries of an earlier attempt")
        self._services.forget_minesweeper()

    # Picks a chapter 1 stage. An unknown one is played as the first.
    def _pick_chapter1(self, request: Request, stage: Optional[int]) -> None:
        nodes = self._history.tables.ch1.nodes
        self._run.point_id = None
        if stage not in nodes:
            self._player.log(f"[gate] WARNING: unknown node_id={stage}, falling back to stage {self._ch1_first}")
            stage = self._ch1_first
        self._run.node_id = stage
        route = self._routes["ch1"]
        self._run.trial_point_id = route.trial_stage
        self._run.trial_floor = nodes[stage].get("floor_idx")
        self._answer(request, route.tower)
