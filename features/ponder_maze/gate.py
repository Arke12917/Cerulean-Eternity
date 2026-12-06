# Time and Thoughts on the game server: saves maze results and battle wins and sends the maze.

from typing import Callable, NamedTuple

from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from core.stage_result import StageResult
from features.ponder_maze import rules

# "Not counted". Not in the game's error table, so the game only sees a failure.
REFUSED = 1


# What the maze uses of other features.
class PonderServices(NamedTuple):
    refresh_tasks: Callable          # resends the task list and shows event tasks that can now be claimed
    push_stage_progress: Callable    # sends a stage's result screen: (tower id, point_win_result=..., and the result fields)
    stage_arguments: Callable        # the extra numbers the game sent when starting the current stage


# One player's side of the maze.
class PonderMaze:
    # `player` is the connection; `services` is what the maze needs from tasks and stages.
    def __init__(self, player: Connection, services: PonderServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the parts of other features the maze uses

    # Tells `router` which messages are the maze's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_activity_ponder_click_red", self._on_seen)
        router.add("c2gs_activity_ponder_report_pass_point", self._on_report)

    # Sends the maze, at login and after results. An error is only logged.
    def push_maze(self) -> None:
        if not self._player.account_id:
            return
        try:
            self._player.push("gs2c_activity_ponder_list", rules.list_body(rules.load(self._player.account_id)))
        except Exception as error:
            self._player.log(f"[gate] push ponder list failed: {error}")

    # A new point was looked at.
    def _on_seen(self, request: Request) -> None:
        number = REFUSED
        if self._player.account_id and request.body.get("activity_id") == rules.ACTIVITY_ID:
            state = rules.load(self._player.account_id)
            if rules.click_red(state, int(request.body.get("id") or 0)):
                rules.save(self._player.account_id, state)
                number = OK
        self._player.reply(request, {"errcode": number})

    # A point was won or lost. The answer goes first, then the maze and the tasks.
    def _on_report(self, request: Request) -> None:
        number = REFUSED
        if self._player.account_id and request.body.get("activity_id") == rules.ACTIVITY_ID:
            state = rules.load(self._player.account_id)
            point, won = int(request.body.get("id") or 0), bool(request.body.get("is_win"))
            if rules.report(state, point, won):
                rules.save(self._player.account_id, state)
                number = OK
                self._player.log(f"[gate] ponder maze point {point} {'cleared' if won else 'lost'} (ponders {state['ponders']})")
            else:
                self._player.log(f"[gate] ponder maze report REFUSED body={request.body}")
        self._player.reply(request, {"errcode": number})
        if number == OK:
            self.push_maze()
            self._services.refresh_tasks()

    # A maze battle was won. The game starts it with [maze activity, battle spot]; the spot is saved and sent.
    def battle_won(self, battle_id: int, stage: dict, result: StageResult) -> None:
        arguments = self._services.stage_arguments()
        if len(arguments) >= 2 and arguments[0] == rules.ACTIVITY_ID:
            state = rules.load(self._player.account_id)
            if rules.battle_node_passed(state, arguments[1]):
                rules.save(self._player.account_id, state)
            try:
                self._player.push("gs2c_activity_ponder_pass_fight_node_update",
                                  {"pass_fight_node": int(arguments[1]), "activity_id": rules.ACTIVITY_ID})
            except Exception as error:
                self._player.log(f"[gate] ponder pass_fight_node_update push failed: {error}")
        try:
            self._services.push_stage_progress(stage["tower_id"], point_win_result=True, elapsed_time=result.elapsed_seconds,
                                               damage_record=result.damage_record, died_hero_count=result.died_hero_count,
                                               blow_count=result.blow_count, condition_progress=result.condition_progress)
        except Exception as error:
            self._player.log(f"[gate] PONDER battle tower_progress push failed: {error}")
        self._player.log(f"[gate] PONDER battle won: battle={battle_id} args={arguments} elapsed={result.elapsed_seconds}")
