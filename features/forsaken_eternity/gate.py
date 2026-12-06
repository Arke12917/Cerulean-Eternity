# Forsaken Eternity on the game server: saves puzzle, music and Möbius results and sends the event's screens.

from typing import Callable, NamedTuple

from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from core.stage_result import StageResult
from features.forsaken_eternity import rules

# "Not counted". Not in the game's error table, so the game only sees a failure.
REFUSED = 1


# What the event uses of other features.
class ForsakenServices(NamedTuple):
    refresh_tasks: Callable          # resends the task list and shows event tasks that can now be claimed
    push_stage_progress: Callable    # sends a stage's result screen: (tower id, point_win_result=..., and the result fields)
    meets_star_goal: Callable        # (star goal, seconds, fallen, hits, progress) -> whether a Möbius star is earned


# One player's side of the event.
class ForsakenEternity:
    # `player` is the connection; `services` is what the event needs from tasks and stages.
    def __init__(self, player: Connection, services: ForsakenServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the parts of other features the event uses

    # Tells `router` which messages are the event's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_puzzle_game_pass_episode", self._on_puzzle_pass)
        router.add("c2gs_activity_music_game_report", self._on_music_report)
        router.add("c2gs_activity_music_game_clicked_red", self._on_music_seen)

    # Sends all three parts' screens, at login. An error is only logged.
    def push_all(self) -> None:
        if not self._player.account_id:
            return
        try:
            state = rules.load(self._player.account_id)
            for message, body in (
                    ("gs2c_activity_mini_game_info", {"activity_id": rules.MOBIUS_ID, "mini_games": rules.mobius_list(state)}),
                    ("gs2c_puzzle_game_list", {"activity_id": rules.PUZZLE_ID, "puzzle_games": rules.puzzle_list(state)}),
                    ("gs2c_activity_music_game_info", {"activity_id": rules.MUSIC_ID, "music_games": rules.music_chapters(state)})):
                self._player.push(message, body)
            self._player.log(f"[gate] pushed Forsaken Eternity minigame data to {self._player.account_id}")
        except Exception as error:
            self._player.log(f"[gate] push forsaken data failed: {error}")

    # A puzzle level was cleared. The level's new state is sent before the answer, and the tasks after it.
    def _on_puzzle_pass(self, request: Request) -> None:
        number = REFUSED
        if self._player.account_id and request.body.get("activity_id") == rules.PUZZLE_ID:
            state = rules.load(self._player.account_id)
            level = int(request.body.get("id") or 0)
            if rules.puzzle_pass(state, level, int(request.body.get("pass_second") or 0)):
                rules.save(self._player.account_id, state)
                number = OK
                self._player.log(f"[gate] puzzle game level {level} cleared in {request.body.get('pass_second')}s")
                self._player.push("gs2c_puzzle_game_update",
                                  {"activity_id": rules.PUZZLE_ID, "puzzle_game": rules.puzzle_entry(state, level)})
            else:
                self._player.log(f"[gate] puzzle game pass REFUSED level={level} body={request.body}")
        self._answer(request, number)

    # A song was played to the end.
    def _on_music_report(self, request: Request) -> None:
        number = REFUSED
        if self._player.account_id and request.body.get("activity_id") == rules.MUSIC_ID:
            state = rules.load(self._player.account_id)
            chapter, song = self._chapter_and_song(request.body)
            score, combo = int(request.body.get("score") or 0), int(request.body.get("combo_num") or 0)
            if rules.music_report(state, chapter, song, score, combo):
                rules.save(self._player.account_id, state)
                number = OK
                self._player.log(f"[gate] music game song {song} (chapter {chapter}) score={score} combo={combo}")
                self._push_music_chapter(state, chapter)
            else:
                self._player.log(f"[gate] music game report REFUSED body={request.body}")
        self._answer(request, number)

    # A new song was looked at. No task depends on it, so tasks are not refreshed.
    def _on_music_seen(self, request: Request) -> None:
        number = REFUSED
        if self._player.account_id and request.body.get("activity_id") == rules.MUSIC_ID:
            state = rules.load(self._player.account_id)
            chapter, song = self._chapter_and_song(request.body)
            if rules.music_read(state, chapter, song):
                rules.save(self._player.account_id, state)
                number = OK
                self._push_music_chapter(state, chapter)
        self._player.reply(request, {"errcode": number})

    # A Möbius battle was won: works out the stars, saves them and shows the result and the updated stage.
    def stage_cleared(self, battle_id: int, stage: dict, result: StageResult) -> None:
        mask = 0
        for index, goal in enumerate(stage["star_conditions"][:rules.STARS_PER_STAGE]):
            if self._services.meets_star_goal(goal, result.elapsed_seconds, result.died_hero_count, result.blow_count,
                                              result.condition_progress):
                mask |= 1 << index
        state = rules.load(self._player.account_id)
        stage_id = rules.mobius_record(state, battle_id, mask)
        rules.save(self._player.account_id, state)
        try:
            self._services.push_stage_progress(stage["tower_id"], point_win_result=True, elapsed_time=result.elapsed_seconds,
                                               damage_record=result.damage_record, died_hero_count=result.died_hero_count,
                                               blow_count=result.blow_count, condition_progress=result.condition_progress)
        except Exception as error:
            self._player.log(f"[gate] MOBIUS result tower_progress push failed: {error}")
        try:
            self._player.push("gs2c_activity_mini_game_update",
                              {"activity_id": rules.MOBIUS_ID, "mini_game": rules.mobius_entry(state, stage_id)})
        except Exception as error:
            self._player.log(f"[gate] MOBIUS mini_game_update push failed: {error}")
        self._services.refresh_tasks()
        self._player.log(f"[gate] MOBIUS cleared: battle={battle_id} stage={stage_id} star_mask={mask:03b} "
                         f"elapsed={result.elapsed_seconds}")

    # Helpers

    # The chapter and song a music message names (0 when missing, which matches nothing).
    @staticmethod
    def _chapter_and_song(body: dict) -> tuple[int, int]:
        return int(body.get("game_id") or 0), int(body.get("episode_id") or 0)

    # Sends one song chapter again after it changed.
    def _push_music_chapter(self, state: dict, chapter: int) -> None:
        self._player.push("gs2c_activity_music_game_update",
                          {"activity_id": rules.MUSIC_ID, "music_game": rules.music_chapter(state, chapter)})

    # Answers with `number`; after a success, refreshes the tasks it may have completed.
    def _answer(self, request: Request, number: int) -> None:
        self._player.reply(request, {"errcode": number})
        if number == OK:
            self._services.refresh_tasks()
