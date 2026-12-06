# The Head Librarian's Authority on the game server: the episode list, fight results and star rewards.

from typing import Callable, NamedTuple, Optional

import state_store
from core import awards
from core.confirm import OK, confirming
from core.connection import Connection
from core.router import Request, Router
from features.head_librarian import data


# What the mode needs from the rest of the server.
class LibrarianServices(NamedTuple):
    meets_star: Callable       # whether a fight met a star goal
    push_progress: Callable    # sends a fight's result screen


# One episode as the episode list shows it. It opens once its group is open and the episode before it is passed.
def entry(account_id: str, episode: int) -> dict:
    progress = state_store.get_linear_progress(account_id) if account_id else {}
    _stage, group, number, _fight, _difficulty = data.EPISODES[episode]
    record = progress.get(str(episode)) or {}
    opening = data.GROUP_OPENING_STAGES.get(group)
    group_open = bool(data.UNLOCK_ALL_GROUPS or (opening is not None and account_id
                                                 and opening in set(state_store.get_finished_node_ids(account_id))))
    previous_passed = number <= 1 or bool((progress.get(str(episode - 1)) or {}).get("passed"))
    return {"id": episode, "star": int(record.get("star", 0)), "passed": bool(record.get("passed")),
            "condition_open": group_open, "front_open": previous_passed, "tip": False}


# One player's Head Librarian fights.
class HeadLibrarian:
    # `player` is the connection; `services` reaches the star goals and result screen.
    def __init__(self, player: Connection, services: LibrarianServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server

    # Tells `router` which messages are the mode's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_linear_gain_star_award", self._on_star_reward)
        router.add("c2gs_linear_remove_tip", confirming(self._player, lambda body: None))    # a "new" dot

    # Sends every episode and the claimed star rewards. An error is only logged.
    def push_list(self) -> None:
        try:
            account_id = self._player.account_id
            episodes = [entry(account_id, episode) for episode in sorted(data.EPISODES)]
            claims = state_store.get_linear_star_claims(account_id) if account_id else []
            self._player.push("gs2c_linear_list", {"linears": episodes,
                                                   "finish_star_ids": [int(claim) for claim in claims]})
            self._player.log(f"[gate] pushed gs2c_linear_list ({len(episodes)} episodes, "
                             f"open={[e['id'] for e in episodes if e['condition_open'] and e['front_open']]}, "
                             f"passed={[e['id'] for e in episodes if e['passed']]}, star_claims={list(claims)})")
        except Exception as error:
            self._player.log(f"[gate] push linear_list failed: {error}")

    # Sends one episode. An error is only logged.
    def push_episode(self, episode: int) -> None:
        try:
            self._player.push("gs2c_linear_update", {"linear": entry(self._player.account_id, episode)})
            self._player.log(f"[gate] pushed gs2c_linear_update (linear_id={episode})")
        except Exception as error:
            self._player.log(f"[gate] push linear_update failed: {error}")

    # A fight was won: records the stars it met, sends the result and this episode and the next in its group.
    def finish(self, stage: int, elapsed_seconds: Optional[float] = None, died_hero_count: int = 0, blow_count: int = 0,
               condition_progress: Optional[dict] = None, damage_record: Optional[list] = None) -> None:
        info = data.STAGES.get(stage)
        if not info:
            return
        episode = info["linear_id"]
        elapsed = 0.0 if elapsed_seconds is None else float(elapsed_seconds)
        counts = condition_progress or {}
        stars = 0    # one bit per star goal met
        for number, goal in enumerate(info.get("star_conditions", [])[:data.STARS_PER_STAGE]):
            if self._services.meets_star(goal, elapsed, died_hero_count, blow_count, counts):
                stars |= 1 << number
        if self._player.account_id:
            state_store.mark_linear_result(self._player.account_id, episode, stars, passed=True)
        try:
            self._services.push_progress(info["tower_id"], point_win_result=True, elapsed_time=elapsed_seconds,
                                         blow_count=blow_count, condition_progress=counts,
                                         damage_record=damage_record)
        except Exception as error:
            self._player.log(f"[gate] LINEAR result tower_progress push failed: {error}")
        self.push_episode(episode)
        following = data.EPISODES.get(episode + 1)
        if following and following[1] == info["group_id"]:
            self.push_episode(episode + 1)
        self._player.log(f"[gate] LINEAR episode cleared: point={stage} (linear_id={episode} g{info['group_id']} "
                         f"s{info['serial']} {info['difficulty']}) star_mask={stars:03b} (time={elapsed:.1f}s "
                         f"hits={blow_count} deaths={died_hero_count} cond_progress={counts})")

    # Claims a star reward. The star total is not checked; each reward is shown only the first time.
    def _on_star_reward(self, request: Request) -> None:
        star_id = (request.body or {}).get("star_id")
        claimed_before = False
        if self._player.account_id and star_id is not None:
            try:
                claimed_before = int(star_id) in {int(c) for c in
                                                  state_store.get_linear_star_claims(self._player.account_id)}
                state_store.mark_linear_star_claim(self._player.account_id, star_id)
            except Exception as error:
                self._player.log(f"[gate] mark_linear_star_claim failed: {error}")
        group_and_stars = data.STAR_REWARDS.get(star_id)
        reward = data.STAR_AWARDS.get(group_and_stars[1]) if group_and_stars else None
        if reward and not claimed_before and request.session_id is not None:
            awards.show(self._player, [awards.entry(item, count) for item, count in reward])
        self._player.log(f"[gate] c2gs_linear_gain_star_award star_id={star_id} (already_claimed={claimed_before})")
        self._player.reply(request, {"errcode": OK})
