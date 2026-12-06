# The messages around a stage on the game server: its tower layout, continuing it and doors between rooms.

from typing import Callable, NamedTuple, Optional

from features.new_player_intro import prologue
import state_store
from features.story_data import storychap
from core.connection import Connection
from core.router import Request, Router
from core.results import OK
from features.story_run.history import RunHistory
from features.story_run.state import CurrentRun


# What these messages need from the rest of the server.
class StageMessageServices(NamedTuple):
    build_tower: Callable     # (tower) -> the layout of the stage being played
    push_progress: Callable   # (tower) sends the tower's progress
    fight: Callable           # () -> this account's fight connection, or None


# One player's stage messages.
class StageMessages:
    # `player` is the connection, `run` what it is playing and `history` the saved chapter runs.
    # `first_tower` is chapter 1's tower, used if a message names none, and `always_fresh` the stages that restart when continued.
    def __init__(self, player: Connection, run: CurrentRun, history: RunHistory, first_tower: int,
                 always_fresh: set, services: StageMessageServices) -> None:
        self._player = player                # the connection these belong to
        self._run = run                      # the run being played
        self._history = history              # the saved chapter runs
        self._first_tower = first_tower      # chapter 1's tower
        self._always_fresh = always_fresh    # chapter 3 stages that restart when continued
        self._services = services            # the rest of the server
        self.last_tower: Optional[int] = None    # the tower the game last asked about

    # Tells `router` which messages these are.
    def register(self, router: Router) -> None:
        router.add("c2gs_towerlist", self._on_tower_list)
        router.add("c2gs_towerinfo", self._on_tower_info)
        router.add("c2gs_tower_tp_next_room_before", self._on_next_room)
        router.add("c2gs_continue_challenge_tower", self._on_continue)

    # The game's tower list is not used: answered empty.
    def _on_tower_list(self, request: Request) -> None:
        self._player.reply(request, {"tower_list": []})

    # The layout of a tower. The intro and side chapters have their own; everything else follows the run.
    def _layout(self, tower: int) -> dict:
        uuid = self._player.uuid or 1
        if self._run.point_id == prologue.POINT_ID:
            return prologue.tower_info(uuid, self._run.trial_floor or 1)
        if self._run.side_active:
            return storychap.tower_info(self._run.node_id, uuid)
        return self._services.build_tower(tower)

    # Answers with a tower's layout, sending its progress first.
    def _on_tower_info(self, request: Request) -> None:
        tower = request.body.get("tower_id", self._first_tower)
        self.last_tower = tower
        self._player.log(f"[gate] c2gs_towerinfo tower_id={tower} stage={self._run.point_id} "
                         f"story stage={self._run.node_id}")
        layout = self._layout(tower)
        self._services.push_progress(tower)
        self._player.reply(request, {"errcode": OK, "tower_info": layout})

    # The game is about to go through a door. It is answered at once, then the fight server is told.
    def _on_next_room(self, request: Request) -> None:
        body = request.body
        self._player.log(f"[gate] c2gs_tower_tp_next_room_before tower_id={body.get('tower_id')} "
                         f"floor_id={body.get('floor_id')} room_num={body.get('room_num')} tp_dir={body.get('tp_dir')}")
        self._player.reply(request, {"errcode": OK})
        try:
            fight = self._services.fight()
            if fight is not None:
                fight.node_exits.handle_tp_next_room_before(body.get("floor_id"), body.get("room_num"), body.get("tp_dir"))
            else:
                self._player.log("[gate] c2gs_tower_tp_next_room_before -- no live fight session; the fight "
                                 "server handles the door itself")
        except Exception as error:
            self._player.log(f"[gate] c2gs_tower_tp_next_room_before -> fight session handoff failed (the game was "
                             f"already answered): {error}")

    # The kind of run saved for resuming.
    def _scope(self) -> str:
        if self._run.ch3_active:
            return "ch3"
        if self._run.ch2_active:
            return "ch2"
        return "point" if self._run.point_id is not None else "ch1"

    # A side chapter stage restarts from its first room; a chapter 3 run goes on at the stage it moved on to.
    def _prepare_continue(self) -> None:
        run = self._run
        if run.side_active and run.node_id in storychap.NODES and self._player.account_id:
            dropped = storychap.reset_persisted(self._player.account_id, run.node_id)
            self._player.log(f"[gate] continue: side chapter stage {run.node_id} restarts from its first room, "
                             f"dropped {dropped} saved room state entries")
        if run.node_id not in self._history.tables.ch3.nodes:
            return
        reached = self._history.latest_ch3_stage()
        if reached is not None and reached > run.node_id:
            self._player.log(f"[gate] continue: the chapter 3 run moved on {run.node_id} -> {reached}")
            run.node_id = reached
        if run.node_id in self._always_fresh:
            self._history.restart_stage(run.node_id)

    # Continues the run being played; the next room entry is told it is a continue.
    def _on_continue(self, request: Request) -> None:
        tower = request.body.get("tower_id", self._first_tower)
        self._run.continuing = True
        self._prepare_continue()
        self._player.log(f"[gate] c2gs_continue_challenge_tower tower_id={tower} -> resuming stage "
                         f"{self._run.node_id}")
        if self._player.account_id:
            state_store.set_active_run(self._player.account_id, self._run.challenge_type, self._scope(),
                                       self._run.point_id, self._run.node_id)
        self._player.reply(request, {"errcode": OK, "tower_id": tower})
