# Echoes of the Past on the game server: the boss list, fight results and the Joint Operations reward.

from typing import Callable, NamedTuple, Optional

import clock
from features.coop import war as coop_war
from features.roster import potential_toggle
import state_store
from core import awards, daily_reset
from core.confirm import confirming
from core.connection import Connection
from core.router import Router
from features.boss_challenge import data

NOT_CLEARED = -1    # the pass time the boss list shows for an episode not yet cleared


# What boss fights need from the rest of the server.
class BossServices(NamedTuple):
    push_progress: Callable     # sends a fight's result screen
    team: Callable              # () -> the squad as the fight showed it
    push_resources: Callable    # sends the currencies
    push_resource: Callable     # sends one currency's new amount


# One boss as the boss list shows it: open, with each episode's best pass time in whole seconds.
def boss_entry(challenge: int, best: dict) -> dict:
    return {"id": challenge, "unlocked": 1, "boss_fight_episodes": [
        {"id": episode, "pass_time": int(best.get(str(episode), NOT_CLEARED)), "is_version_reset": False}
        for episode in data.CHALLENGES.get(challenge, [])]}


# One player's boss fights.
class BossChallenge:
    # `player` is the connection; `services` reaches the result screen and squad.
    def __init__(self, player: Connection, services: BossServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server
        self.joint_awards = None     # the reward the last Joint Operations result screen lists

    # Tells `router` which messages are about bosses, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_read_boss_fight_reset_data",
                   confirming(self._player, lambda body: None))    # a "reset" notice, which is not saved

    # The account's best pass times, as {episode: seconds}.
    def _best_times(self) -> dict:
        return state_store.get_boss_fight_pass_times(self._player.account_id) if self._player.account_id else {}

    # Sends every boss. An error is only logged.
    def push_list(self) -> None:
        try:
            best = self._best_times()
            listed = [boss_entry(challenge, best) for challenge in data.CHALLENGES]
            self._player.push("gs2c_boss_fight_list", {"boss_fights": listed})
            cleared = {episode: time for episode, time in best.items() if int(time) > NOT_CLEARED}
            self._player.log(f"[gate] pushed gs2c_boss_fight_list ({len(listed)} challenges x "
                             f"{data.DIFFICULTIES} episodes, cleared={cleared})")
        except Exception as error:
            self._player.log(f"[gate] push boss_fight_list failed: {error}")

    # Sends one boss. An error is only logged.
    def push_boss(self, challenge: int) -> None:
        try:
            self._player.push("gs2c_boss_fight_update", {"boss_fight": boss_entry(challenge, self._best_times())})
            self._player.log(f"[gate] pushed gs2c_boss_fight_update (challenge {challenge})")
        except Exception as error:
            self._player.log(f"[gate] push boss_fight_update failed: {error}")

    # A fight ended, as the fight server reports. A boss win saves its time and squad and updates the boss.
    # Training records nothing, and a Joint Operations win may pay its reward.
    def finish(self, stage: int, elapsed_seconds, damage_record=None, won: bool = False) -> None:
        info = data.STAGES.get(stage)
        if not info or info.get("training"):
            return
        if info.get("joint"):
            self.joint_awards = None
            if won:
                try:
                    self._pay_joint_reward()
                except Exception as error:
                    self._player.log(f"[gate] joint clear reward failed: {error}")
            self._send_result(info, elapsed_seconds, damage_record, "joint result")
            return
        seconds = int(round(elapsed_seconds))
        if self._player.account_id:
            state_store.mark_boss_fight_pass_time(self._player.account_id, info["base_id"], seconds,
                                                  squad=self._squad_record())
        self._send_result(info, elapsed_seconds, damage_record, "BOSS result")
        self.push_boss(info["challenge_id"])
        self._player.log(f"[gate] BOSS episode cleared: point={stage} (ch{info['challenge_id']} "
                         f"{info['difficulty']}, base {info['base_id']}) in {seconds}s")

    # The squad saved with a boss time, with each character's potentials, or None if it cannot be read.
    def _squad_record(self) -> Optional[list]:
        try:
            return [dict(member, pot=potential_toggle.active_count(self._player.account_id, member["buddy_id"]))
                    for member in self._services.team()]
        except Exception as error:
            self._player.log(f"[gate] BOSS squad snapshot failed: {error}")
            return None

    # Sends the result screen. An error is only logged, under `what`.
    def _send_result(self, info: dict, elapsed_seconds, damage_record, what: str) -> None:
        try:
            self._services.push_progress(info["tower_id"], point_win_result=True, elapsed_time=elapsed_seconds,
                                         damage_record=damage_record)
        except Exception as error:
            self._player.log(f"[gate] {what} tower_progress push failed: {error}")

    # Pays the day's reward for the co-op difficulty played, if not paid yet.
    def _pay_joint_reward(self) -> None:
        account_id = self._player.account_id
        difficulty = coop_war.war_difficulty(account_id)
        count = data.JOINT_REWARDS.get(difficulty)
        if not count:
            self._player.log(f"[gate] joint clear: no reward for {account_id} "
                             f"(no co-op difficulty on record: {difficulty})")
            return
        today = daily_reset.day_index(int(clock.time()))
        if not state_store.grant_res_daily(account_id, f"joint_clear:{difficulty}", today, data.JOINT_REWARD_ITEM,
                                           count):
            self._player.log(f"[gate] joint clear: today's reward for difficulty {difficulty} was already given "
                             f"to {account_id}")
            return
        self._services.push_resources()
        self._services.push_resource(data.JOINT_REWARD_ITEM)
        self.joint_awards = [awards.entry(data.JOINT_REWARD_ITEM, count)]
        self._player.log(f"[gate] joint clear reward: {count} x item {data.JOINT_REWARD_ITEM} for {account_id} "
                         f"(difficulty {difficulty})")
