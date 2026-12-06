# The Tome of Fate run on the game server: starting it, its segments, floors and result.
# The fight server calls most of this as the run is played.

from typing import Callable, NamedTuple, Optional

import state_store
import test_rig
from core.connection import Connection
from core import run_quit
from features.achievements import rules as achievement_rules
from features.tome_of_fate import data, run, tower
from features.tome_of_fate import course_data
from features.tome_of_fate import run_data


# What a run needs from the rest of the server.
class RunServices(NamedTuple):
    current_stage: Callable        # () -> the stage the connection is playing
    team: Callable                 # () -> the squad as the fight shows it
    team_leader: Callable          # () -> the squad leader's position
    tower_uuid: Callable           # () -> the number identifying this connection's tower
    push_progress: Callable        # sends a fight's result screen
    push_resources: Callable       # sends the currencies
    push_resource: Callable        # sends one currency's new amount
    grant_items: Callable          # gives items and shows them
    push_achievements: Callable    # re-sends achievements of the given conditions
    unlock_album: Callable         # (section, entry) adds an album entry
    rings: object                  # the TomeRings of this connection
    saves: object                  # the TomeSaves of this connection


# One player's Tome of Fate run.
class TomeRun:
    # `player` is the connection; `services` reaches the rest of the server.
    def __init__(self, player: Connection, services: RunServices) -> None:
        self._player = player          # the connection this belongs to
        self._services = services      # the rest of the server
        self.state = run.RunState()    # the run being played, which the fight server reads

    # Starting, saving and resuming

    # Starts a run on a ring with the sect picked in the lobby, forgetting any unfinished run.
    def start(self, school: Optional[int]) -> None:
        self.state.start(school)
        if self._player.account_id:
            state_store.clear_curse_ring_active_run(self._player.account_id)

    # Starts a quick clear from the picked save. Returns the answer, 0 if started.
    def start_quick(self, stage: int, info: dict, body: dict) -> int:
        answer, quick = self._services.saves.start_quick(stage, info, body)
        if not answer:
            self.state.quick, self.state.school = quick, quick["file"].get("sect")
        return answer

    # At login, goes back to the floor of an unfinished run. A run on a stage that no longer exists is dropped.
    def restore_floor(self) -> None:
        account_id = self._player.account_id
        if not account_id:
            return
        saved = state_store.get_curse_ring_active_run(account_id)
        if not saved:
            return
        stage = saved.get("episode_id")
        if stage not in data.STAGES:
            state_store.clear_curse_ring_active_run(account_id)
            return
        self.state.floor = max(1, min(int(saved.get("floor_idx", 1)), len(data.STAGES[stage]["floors"])))
        self._player.log(f"[gate] restored curse_ring_active_run: episode_id={stage} floor_idx={self.state.floor}")

    # The state the fight server saves with the run.
    def snapshot(self) -> dict:
        return self.state.snapshot()

    # Takes back a saved state and sends its segments and waiting offer.
    def restore(self, saved: dict) -> None:
        self.state.restore(saved)
        offer = self.state.offer
        self._player.push("gs2c_curse_equation_list", {
            "equations": [{"id": segment_id, **{name: value for name, value in segment.items()
                                                if name in ("branch_id", "level")}}
                          for segment_id, segment in self.state.segments.items()],
            "equation_drops": [offer] if offer else []})
        levels = {key: (segment.get("branch_id"), segment.get("level")) for key, segment in self.state.segments.items()}
        self._player.log(f"[gate] CURSE_RING run state restored: school={self.state.school} segments={levels} "
                         f"pending offer={'yes' if offer else 'no'}")

    # The tower of the ring being played.
    def tower_info(self, tower_id: int) -> dict:
        stage = self._services.current_stage()
        account_id = self._player.account_id
        result = (state_store.get_curse_run_result(account_id, stage) if account_id else None) or {}
        return tower.tower(stage, data.STAGES[stage], tower_id, self.state.floor, self._services.tower_uuid() or 1,
                           result, self._services.team(), self._services.team_leader())

    # Floors and results

    # Resends the tower when the player leaves a ring fight mid-run, so the run can be picked up.
    def keep_on_quit(self) -> None:
        run_quit.resend_tower(self._player, self._services, data.STAGES, "CURSE_RING")

    # Moves the run to `floor` and sends the tower. Ignored for a stage other than the one being played.
    def advance_floor(self, stage: int, floor: int) -> None:
        current = self._services.current_stage()
        if stage != current or stage not in data.STAGES:
            self._player.log(f"[gate] push_curse_floor_advance skipped -- point_id={stage} current={current}")
            return
        self.state.floor = floor
        self._services.push_progress(data.STAGES[stage]["tower_id"])
        self._player.log(f"[gate] CURSE_RING floor advance -> pushed gs2c_tower_progress floor_idx={floor}")

    # Gives the reward of a task card completed in a fight.
    def grant_task_reward(self, item: int, count: int) -> None:
        if not self._player.account_id:
            return
        self._services.grant_items([(item, count)])
        self._player.log(f"[gate] CURSE_RING task reward granted: item {item} x{count}")

    # A ring was completed: pays it and, for a normal run, records it and keeps its build to be saved.
    # A quick clear also takes its keys and opens one chest per key.
    def finish(self, stage: int, fight_round: int, main_pos: int, ability_count: int = 0, ornament_count: int = 0,
               build: dict = None, elapsed_seconds: Optional[float] = None, damage_record: Optional[list] = None) -> None:
        info = data.STAGES.get(stage)
        if not info or not self._player.account_id:
            return
        reward = info["reward_count"]
        quick = self.state.quick if info["config_id"] in data.QUICK_RING_IDS else None
        if quick:
            reward *= quick["mult"]
        self._services.grant_items([(data.BLESSING_ITEM, reward)])
        if quick:
            self._finish_quick(stage, info, quick, reward, elapsed_seconds, damage_record)
            return
        self._services.rings.record_floors_passed(stage, len(info["floors"]))
        state_store.set_curse_run_result(self._player.account_id, stage, {
            "fight_round": fight_round, "main_pos": main_pos, "ability_count": int(ability_count),
            "ornament_count": int(ornament_count), "reward_item": data.BLESSING_ITEM, "reward_count": reward})
        self._services.push_achievements(run_data.RING_CLEARED_ACHIEVEMENTS)
        self._player.log(f"[gate] CURSE_RING run complete: point={stage} fight_round={fight_round} -- "
                         f"granted item {data.BLESSING_ITEM} x{reward}")
        if build is not None:
            self._services.saves.keep_run_build(stage, build, self.state.segments, self.state.school)

    # The rest of a quick clear's win: keys, chests and the result screen listing what was received.
    def _finish_quick(self, stage: int, info: dict, quick: dict, reward: int, elapsed_seconds: float, damage_record: list) -> None:
        keys = int(quick.get("keys") or 0)
        if quick.get("key_item") and keys:
            held = state_store.get_res_amounts(self._player.account_id).get(quick["key_item"], 0)
            keys = min(keys, held)
            if keys:
                state_store.add_res_amount(self._player.account_id, quick["key_item"], -keys)
                self._services.push_resources()
                self._services.push_resource(quick["key_item"])
            self._player.log(f"[gate] CURSE_RING quick fight keys taken on the win: {keys} of item {quick['key_item']}")
        chest = self._services.rings.open_quick_chests(info, keys)
        self.state.quick_awards = ([{"id": data.BLESSING_ITEM, "count": reward}]
                                   + [{"id": item, "count": count} for item, count in sorted(chest.items()) if count > 0])
        if elapsed_seconds is not None:
            try:
                self._services.push_progress(info["tower_id"], point_win_result=True, elapsed_time=elapsed_seconds,
                                             damage_record=damage_record)
            except Exception as error:
                self._player.log(f"[gate] CURSE_RING quick fight result tower_progress push failed: {error}")
        self.state.quick = None    # only after the result screen, which reads it
        took = "" if elapsed_seconds is None else f" in {elapsed_seconds:.0f}s"
        self._player.log(f"[gate] CURSE_RING quick fight won: point={stage} x{quick['mult']} -> "
                         f"item {data.BLESSING_ITEM} x{reward}{took}")

    # Word segments

    # Offers the sect's opening segments once per run. The game shows only an offer sent in the start room.
    def maybe_offer_segments(self) -> None:
        if not run_data.OFFER_SEGMENTS or self.state.offered or self.state.school is None:
            return
        group_id = test_rig.forced_segment_group() or run.opening_group(int(self.state.school))
        if group_id is None:
            self._player.log(f"[gate] CURSE_RING school={self.state.school} has no segment group")
            return
        self.state.offer = run.make_offer(self.state, self._services.current_stage(), group_id)
        self.state.offered = True
        self._player.push("gs2c_curse_equation_list", {
            "equations": [{"id": segment_id, **segment} for segment_id, segment in self.state.segments.items()],
            "equation_drops": [self.state.offer]})
        self._player.log(f"[gate] CURSE_RING segment drop pushed: school={self.state.school} "
                         f"group={group_id} offer={self.state.offer['drop_equations']}")

    # Takes a segment from the offer. Returns the answer, 0 if taken.
    def select_segment(self, offer_number: int, position: int) -> int:
        segment_id = run.select(self.state, offer_number, position)
        if segment_id is None:
            return data.BAD_REQUEST
        self._services.unlock_album(course_data.EQUATION, segment_id)
        self._push_segment(segment_id, 0, 0)
        self._player.log(f"[gate] CURSE_RING segment {segment_id} chosen, branch 0")
        return 0

    # Redraws the offer. Returns (answer, the new offer or None).
    def refresh_segments(self, offer_number: int) -> tuple:
        return run.refresh(self.state, self._services.current_stage(), offer_number)

    # Raises segments to what the fight server's word fragment counts allow, announcing each.
    def sync_segment_levels(self, counts: dict) -> None:
        for segment_id, segment in run.raise_levels(self.state, counts):
            self._segment_achievements(upgraded=True)
            self._push_segment(segment_id, segment["branch_id"], segment["level"])
            note = "" if segment["branch_id"] else " (no branch yet: client opens its branch chooser)"
            self._player.log(f"[gate] CURSE_RING segment {segment_id} reached level {segment['level']}{note}")

    # Gives a segment its branch, which may raise it at once. Returns the answer, 0 if given.
    def select_branch(self, segment_id: int, branch_id: int) -> int:
        segment = run.choose_branch(self.state, segment_id, branch_id)
        if segment is None:
            return data.BAD_REQUEST
        self._segment_achievements(upgraded=False)
        self._push_segment(segment_id, branch_id, segment["level"])
        self.sync_segment_levels(self.state.phrase_counts or {})
        self._player.log(f"[gate] CURSE_RING segment {segment_id} branch {branch_id} chosen")
        wanted = segment.pop("rig_target_level", None)    # left by a developer's level order
        if wanted and int(wanted) > segment["level"]:
            segment["level"] = int(wanted)
            self._push_segment(segment_id, segment["branch_id"], segment["level"])
            self._player.log(f"[gate] TEST RIG segment {segment_id} pushed straight on to level {segment['level']} "
                             "after the branch pick")
        return 0

    # A developer's order setting a segment's level on branch position `path` (from 1, or 0 to let the player pick).
    def force_segment_level(self, segment_id: int, level: int, path: int = 1) -> None:
        if not run.force_level(self.state, segment_id, level, path):
            return
        segment = self.state.segments[segment_id]
        self._push_segment(segment_id, segment["branch_id"], segment["level"])
        if not path:
            self._player.log(f"[gate] TEST RIG segment {segment_id}: level 1 with no branch (chooser opens); "
                             f"will push on to level {int(level)} after the pick")
        else:
            self._player.log(f"[gate] TEST RIG segment {segment_id} set to level {segment['level']} "
                             f"on branch {segment['branch_id']}")

    # Sends one segment's branch and level.
    def _push_segment(self, segment_id: int, branch_id: int, level: int) -> None:
        self._player.push("gs2c_curse_equation_update",
                          {"equation": {"id": segment_id, "branch_id": branch_id, "level": level}})

    # Counts a segment activated, and upgraded if it was, then re-sends those achievements. Errors are only logged.
    def _segment_achievements(self, upgraded: bool) -> None:
        try:
            achievement_rules.bump(self._player.account_id, "tome_frag_activate")
            conditions = set(run_data.ACTIVATED_ACHIEVEMENTS)
            if upgraded:
                achievement_rules.bump(self._player.account_id, "tome_seg_upgrade")
                conditions |= run_data.UPGRADED_ACHIEVEMENTS
            self._services.push_achievements(conditions)
        except Exception as error:
            self._player.log(f"[gate] tome segment achievement failed: {error}")
