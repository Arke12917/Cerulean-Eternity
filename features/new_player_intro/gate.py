# The new player intro on the game server. Its progress and floors are in features/new_player_intro/prologue.py.

import account_store
from features.new_player_intro import prologue
from core import results
from core.connection import Connection
from core.router import Request, Router
from features.story_run.state import CurrentRun


# One player's new player intro.
class NewPlayerIntro:
    # `player` is the connection; `run` is what it is playing.
    def __init__(self, player: Connection, run: CurrentRun) -> None:
        self._player = player          # the connection this belongs to
        self._run = run                # the stage being played

    # Sets the server up to play the intro's tower, from the floor the account reached, with the preset team.
    # The floor's saved scene state is dropped, so the floor starts fresh.
    def _start_run(self) -> None:
        self._run.end()
        floor = prologue.resume_floor(self._player.account_id)
        self._run.point_id = prologue.POINT_ID
        self._run.challenge_type = prologue.CHALLENGE_TYPE
        self._run.trial_point_id = prologue.POINT_ID
        self._run.trial_floor = floor
        self._run.team = prologue.team(floor)
        dropped = prologue.reset_scene_state(self._player.account_id)
        self._player.log(f"[gate] prologue entry at floor {floor}, preset team "
                         f"{[member['buddy_id'] for member in self._run.team['buddys']]}, "
                         f"dropped {dropped} saved scene state entries")

    # Marks the intro as passed without playing it (the developer command behind the debug panel's Skip Prologue button).
    # Returns whether the account had an intro that was still due; a change is saved at once.
    def skip(self) -> bool:
        account_id = self._player.account_id
        if prologue.pending(account_id) is None:
            return False
        prologue.mark_passed(account_id)
        account_store.get_store().flush_now(account_id)
        self._player.log("[gate] new player intro skipped by developer command")
        return True

    # Tells `router` which messages are the intro's.
    def register(self, router: Router) -> None:
        router.add("c2gs_newbie_enter_tower", self._on_enter)
        router.add("c2gs_newbie_read_story", self._on_progress)
        router.add("c2gs_newbie_pass_tower", self._on_progress)

    # At login, tells an account that has not finished the intro what is left. An error is only logged.
    def push_info(self) -> None:
        try:
            body = prologue.newbie_info(self._player.account_id) if self._player.account_id else None
            if body is None:
                return
            self._player.push("gs2c_newbie_info", body)
            self._player.log(f"[gate] pushed gs2c_newbie_info {body}")
        except Exception as error:
            self._player.log(f"[gate] push newbie_info failed: {error}")

    # Starts the intro's tower if the account has not finished the intro.
    def _on_enter(self, request: Request) -> None:
        pending = prologue.pending(self._player.account_id) is not None
        if pending:
            self._start_run()
        self._player.reply(request, {"errcode": results.OK if pending else results.REFUSED,
                                     "tower_id": prologue.TOWER_ID})
        outcome = "tower %d" % prologue.TOWER_ID if pending else "refused (nothing pending)"
        self._player.log(f"[gate] c2gs_newbie_enter_tower -> {outcome}")

    # Records that the intro's story was read or its tower passed. A change is saved at once, not a second later.
    def _on_progress(self, request: Request) -> None:
        passed = request.name == "c2gs_newbie_pass_tower"
        record = prologue.mark_passed if passed else prologue.mark_story_read
        changed = record(self._player.account_id)
        if changed:
            account_store.get_store().flush_now(self._player.account_id)
        self._player.reply(request, {"errcode": results.OK})
        self._player.log(f"[gate] {request.name} (recorded={changed})")
