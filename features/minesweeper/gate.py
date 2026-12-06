# Minesweeper on the game server: the board requests, and battles started from a tile.

from typing import Callable, NamedTuple, Optional

import test_rig
from core import awards
from core.connection import Connection
from core.router import Request, Router
from features.minesweeper import data, rules


# What Minesweeper needs from the rest of the server.
class MineServices(NamedTuple):
    seer_level: Callable       # () -> the player's Seer level, which picks the tier
    grant_items: Callable      # gives items and shows them
    battle_args: Callable      # () -> the extra numbers the game sent when it started the battle
    team: Callable             # () -> the squad's character ids
    push_progress: Callable    # sends a fight's result screen


# The open tier as one request sees it.
class OpenTier(NamedTuple):
    saved: dict        # the account's whole event progress, which is what gets saved
    chapter_id: int    # the tier
    progress: dict     # that tier's part of `saved`


# One player's Minesweeper.
class Minesweeper:
    # `player` is the connection; `services` reaches levels, items and the fight.
    def __init__(self, player: Connection, services: MineServices) -> None:
        self._player = player          # the connection this belongs to
        self._services = services      # the rest of the server
        self._won_battle = None        # a won tile battle waiting for the result screen to be confirmed

    # Tells `router` which messages are the event's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_activity_minesweeper_open_game", self._on_request)
        router.add("c2gs_activity_minesweeper_open_grid", self._on_request)
        router.add("c2gs_activity_minesweeper_use_grid", self._on_request)
        router.add("c2gs_activity_minesweeper_reset_floor", self._on_request)
        router.add("c2gs_activity_minesweeper_open_all_grid", self._on_request)
        router.add("c2gs_minesweeper_remove_bless", self._on_request)
        router.add("c2gs_minesweeper_chapter_settlement", self._on_request)
        router.add("c2gs_activity_minesweeper_score_award_gain", self._on_request)

    # The open tier, or None while logged out or outside the event.
    def _open_tier(self) -> Optional[OpenTier]:
        if not self._player.account_id:
            return None
        group = rules.active_group()
        if group is None:
            return None
        saved = rules.load(self._player.account_id)
        chapter_id = rules.current_chapter(saved, group, self._services.seer_level())
        return OpenTier(saved, chapter_id, rules.tier_state(saved, chapter_id))

    # Pushes

    # Sends the open tier, with the floor's tiles unless not wanted. An error is only logged.
    def push_info(self, with_tiles: bool = True) -> None:
        try:
            tier = self._open_tier()
            if tier is None:
                return
            self._player.push("gs2c_activity_minesweeper_info", {
                "activity_id": data.ACTIVITY_ID,
                "minesweeper_chapter": [rules.entry(tier.chapter_id, tier.progress, with_tiles)]})
        except Exception as error:
            self._player.log(f"[gate] push minesweeper_info failed: {error}")

    # Sends changed tiles, if any. An error is only logged.
    def push_tiles(self, chapter_id: int, tiles: list) -> None:
        if not tiles:
            return
        try:
            self._player.push("gs2c_activity_minesweeper_grid_update", {
                "activity_id": data.ACTIVITY_ID, "chapter_id": chapter_id, "grids": [dict(tile) for tile in tiles]})
        except Exception as error:
            self._player.log(f"[gate] push minesweeper_grid_update failed: {error}")

    # Requests

    # Applies a request to the tier.
    # Returns (answer, pushes before the answer, pushes after it), where each push is a function to call.
    def _apply(self, tier: OpenTier, message: str, body: dict) -> tuple[int, list, list]:
        info = lambda with_tiles=True: lambda: self.push_info(with_tiles)
        tiles = lambda changed: lambda: self.push_tiles(tier.chapter_id, changed)
        run = tier.progress.get("run")
        if message == "c2gs_activity_minesweeper_open_game":
            if not run:
                rules.start_run(tier.progress, tier.chapter_id)
            return 0, [info()], []
        if message == "c2gs_activity_minesweeper_score_award_gain":
            items = rules.claim_score_awards(tier.chapter_id, tier.progress)
            if items:
                self._services.grant_items(items, source_system_id=awards.NO_SOURCE)
            return 0, [info(False)], []
        if not run:
            return data.REFUSED, [], []
        if message == "c2gs_activity_minesweeper_open_grid":
            answer, _changed = rules.open_tile(run, int(body.get("grid_index") or 0))
            return answer, [], []
        if message == "c2gs_activity_minesweeper_use_grid":
            answer, changed, new_floor = rules.use_tile(tier.chapter_id, run, int(body.get("grid_index") or 0),
                                                        list(body.get("args") or []))
            if answer:
                return answer, [], []
            return answer, [info()] if new_floor else [tiles(changed), info()], []
        if message == "c2gs_activity_minesweeper_reset_floor":
            rules.reset_floor(tier.chapter_id, run)
            return 0, [info()], []
        if message == "c2gs_activity_minesweeper_open_all_grid":
            return 0, [], [tiles(rules.open_all(run)), info()]
        if message == "c2gs_minesweeper_remove_bless":
            answer = rules.remove_blessing(run, int(body.get("bless_id") or 0))
            return answer, [] if answer else [info()], []
        score = rules.settle(tier.progress)    # the remaining message settles the run
        self._player.log(f"[gate] minesweeper settlement chapter={tier.chapter_id} score={score} "
                         f"history={tier.progress['history']} knowledge={tier.progress['knowledge']}")
        return 0, [], [info(False)]

    # Applies a request, saves on success and answers, with some updates sent before the answer and some after.
    def _on_request(self, request: Request) -> None:
        tier = self._open_tier()
        answer, before, after = data.REFUSED, [], []
        if tier is not None and request.body.get("activity_id") == data.ACTIVITY_ID:
            answer, before, after = self._apply(tier, request.name, request.body)
            if not answer:
                rules.save(self._player.account_id, tier.saved)
            for push in before:
                push()
            if answer:
                self._player.log(f"[gate] {request.name} refused (errcode {answer}) body={request.body}")
        self._player.reply(request, {"errcode": answer})
        for push in after:
            push()

    # Battles started from a tile

    # Forgets a won battle, when another stage is started.
    def forget_battle(self) -> None:
        self._won_battle = None

    # A tile battle was won: remembers it until the result screen is confirmed, and sends that screen.
    def battle_result(self, point_id: int, info: dict, elapsed_seconds: int, damage_record: list, died_hero_count: int, blow_count: int,
                      condition_progress: dict) -> None:
        arguments = list(self._services.battle_args() or [])    # [event, tier group, tile]
        team = self._services.team()
        if len(arguments) >= 3 and arguments[0] == data.ACTIVITY_ID:
            self._won_battle = {"index": int(arguments[2]), "elapsed": elapsed_seconds, "buddies": team}
        try:
            self._services.push_progress(info["tower_id"], point_win_result=True, elapsed_time=elapsed_seconds,
                                         damage_record=damage_record, died_hero_count=died_hero_count,
                                         blow_count=blow_count, condition_progress=condition_progress)
        except Exception as error:
            self._player.log(f"[gate] MINESWEEPER battle tower_progress push failed: {error}")
        self._player.log(f"[gate] MINESWEEPER battle won: point={point_id} args={arguments} "
                         f"elapsed={elapsed_seconds} team={team}")

    # The result screen was closed: if confirmed, without playing again, the won battle takes effect.
    def settle_battle(self, confirmed: bool, again: bool) -> None:
        won, self._won_battle = self._won_battle, None
        if not won or not confirmed or again:
            return
        tier = self._open_tier()
        if tier is None or not tier.progress.get("run"):
            return
        run = tier.progress["run"]
        changed, cost = rules.battle_won(tier.chapter_id, run, won["index"], won["elapsed"], won["buddies"])
        if not changed:
            return
        rules.save(self._player.account_id, tier.saved)
        self._player.log(f"[gate] minesweeper grid {won['index']} settled: hp -{cost} -> {run['hp']}, "
                         f"score {run['score']}, grid now {changed[0]['grid_id']}")
        self.push_tiles(tier.chapter_id, changed)
        self.push_info()

    # The (skill, level) pairs the fight server casts in a tile battle, with the developer's test switches.
    def battle_skills(self) -> list:
        tier = self._open_tier()
        if tier is None or not tier.progress.get("run"):
            return []
        only = test_rig.minesweeper_only_magics()
        if only:
            return list(only.items())
        skills = rules.battle_skills(tier.chapter_id, tier.progress)
        if test_rig.minesweeper_all_strategies():
            held = {skill for skill, _level in skills}
            every = rules.all_blessing_skills(test_rig.minesweeper_all_strategies_level())
            skills += [pair for pair in every if pair[0] not in held]
        skipped = set(test_rig.minesweeper_skip_magics())
        return [pair for pair in skills if pair[0] not in skipped]
