# Finishing story stages on the game server: their rewards and the stages they unlock.

from typing import Callable, NamedTuple

import clock
from features.seer_level import seer
import state_store
from features.story_data import storychap
from core import node_states
from core.connection import Connection
from core.router import Request, Router
from core.results import OK
from features.chapter_lists.gate import ChapterTables
from features.inventory import data as inventory_data
from features.stage_flow import data
from features.story_run.state import CurrentRun
from features.wardrobe import data as wardrobe_data

SIDE_RUN = 10    # the challenge type of a side chapter run saved for resuming


# What finishing a story stage touches in the rest of the server.
class StoryNodeServices(NamedTuple):
    grant_items: Callable          # gives rewards
    refresh_tasks: Callable        # (stage) updates the tasks that count it
    push_achievements: Callable    # re-sends achievements of the given conditions
    push_progress: Callable        # (tower) sends the tower's progress
    open_systems: Callable         # (stage) tells the game which systems finishing the stage opens
    refresh_events: Callable       # () re-sends the hub events, which a finished stage may have opened
    owned_pictures: Callable       # () the picture frame pictures the account owns


# One player's story stages.
class StoryNodes:
    # `player` is the connection, `run` what it is playing and `tables` the story tables.
    def __init__(self, player: Connection, run: CurrentRun, tables: ChapterTables, services: StoryNodeServices) -> None:
        self._player = player        # the connection this belongs to
        self._run = run              # the run being played
        self._tables = tables        # which stages follow which
        self._services = services    # the rest of the server
        self._rewarded_at: dict = {}       # story stage -> when its rewards were last given, on this connection

    # Tells `router` which messages finish story stages.
    def register(self, router: Router) -> None:
        router.add("c2gs_chapter_node_play_story", self._on_play_story)

    # Rewards

    # Gives a cleared story stage's rewards, first clear or repeat, with Seer experience for its stamina,
    # then makes sure the stage's pictures are owned: a clear that was reported twice, or a picture that was lost, still ends with the picture.
    # A first clear also updates tasks, opens systems and hub events, and updates the picture frame achievement.
    def grant_rewards(self, stage: int, first: bool) -> None:
        self._pay_rewards(stage, first)
        self._regive_pictures(stage)

    # The pictures `stage` gives on its first clear that the account does not own, as (picture, 1) pairs.
    # A picture is owned when its gate stage is finished or it was given as a reward (wardrobe's owned_pictures).
    def _missing_pictures(self, stage: int) -> list:
        row = data.STAGE_REWARDS.get(int(stage)) if self._player.account_id else None
        if not row:
            return []
        pictures = [item for item, count in row["first"] if count > 0 and item in wardrobe_data.ALL_PICTURES]
        if not pictures:
            return []
        owned = set(self._services.owned_pictures())
        return [(picture, 1) for picture in pictures if picture not in owned]

    # Gives the pictures of a cleared stage that the account does not own yet (first clear or repeat; the check is made again on every clear).
    # Giving a picture saves it and sends it to the game, so it can be hung at once.
    def _regive_pictures(self, stage: int) -> None:
        missing = self._missing_pictures(stage)
        if not missing:
            return
        self._services.grant_items(missing, popup=False)
        self._player.log(f"[gate] node {stage} cleared but its pictures were not owned; given again: {missing}")

    # Gives the rewards of the first stage of chapters 2 and 3, which the chapter map lists as finished from the start
    # (chapter_lists.rules.add_chapter_nodes), so it is never cleared by playing it and its rewards (and picture) would never be given.
    # The stage is settled as finished and paid like any first clear once its chapter is open: the EX stage that opens the chapter was cleared,
    # or a stage of the chapter was finished. Does nothing for a stage that is already saved as finished.
    def settle_openings(self) -> None:
        account_id = self._player.account_id
        if not account_id:
            return
        finished = set(state_store.get_finished_node_ids(account_id))
        for chapter in (self._tables.second, self._tables.third):
            if not chapter.nodes:
                continue
            opening = min(chapter.nodes)
            opened_by_ex = chapter.unlocked_by is not None and state_store.get_ex_point_best_time(account_id, chapter.unlocked_by) is not None
            if opening in finished or not (opened_by_ex or finished & set(chapter.nodes)):
                continue
            self._player.log(f"[gate] chapter opening stage {opening} was listed as finished but never cleared; settling it")
            self.grant_rewards(opening, state_store.mark_node_finished(account_id, opening))

    # Gives a cleared story stage's rewards, first clear or repeat, with Seer experience for its stamina.
    # A first clear also updates tasks, opens systems and hub events, and updates the picture frame achievement.
    def _pay_rewards(self, stage: int, first: bool) -> None:
        if first and self._player.account_id:
            self._services.refresh_tasks(stage)
            self._services.open_systems(stage)
            self._services.refresh_events()    # every path that finishes a stage ends here; only some refreshed the events
            if int(stage) in wardrobe_data.PICTURE_STAGES.values():
                self._services.push_achievements(inventory_data.PICTURE_ACHIEVEMENTS)
        row = data.STAGE_REWARDS.get(int(stage)) if self._player.account_id else None
        if not row:
            return
        now = clock.time()
        if now - self._rewarded_at.get(int(stage), 0) < data.REPEAT_GUARD_SECONDS:
            return
        self._rewarded_at[int(stage)] = now
        cost = row["cost"] if first else row["repeat_cost"]
        items = [(item, count + cost * data.EXP_PER_STAMINA if item == seer.EXP_ITEM else count)
                 for item, count in (row["first"] if first else row["repeat_"])]
        if items:
            self._services.grant_items(items, popup=False)
            self._player.log(f"[gate] node {stage} {'first' if first else 'repeat'} clear rewards: {items}")

    # Gives the Seer experience for `cost` stamina spent `multiple` times, and returns it.
    def grant_stage_exp(self, cost: int, multiple: int = 1) -> int:
        experience = int(cost) * max(1, int(multiple)) * data.EXP_PER_STAMINA
        if experience > 0 and self._player.account_id:
            self._services.grant_items([(seer.EXP_ITEM, experience)], popup=False)
        return experience

    # Pushes

    # Sends stages' new states on the chapter map.
    def push_unlock(self, body: dict) -> None:
        self._player.push("gs2c_chapter_node_unlock", body)
        self._player.log(f"[gate] pushed gs2c_chapter_node_unlock {body}")

    # Sends a finished stage's result.
    def push_save(self, body: dict) -> None:
        self._player.push("gs2c_chapter_node_save", body)
        self._player.log(f"[gate] pushed gs2c_chapter_node_save {body}")

    # Finishing

    # The next main stage after `stage` and the story-only stages that open with it.
    def _unlocked_after(self, stage: int) -> tuple:
        if stage in storychap.NODES:
            opened = storychap.unlocks_after(stage)
            return (opened[0] if opened else None), opened[1:]
        for chapter in (self._tables.second, self._tables.third):
            if stage in chapter.nodes:
                return chapter.next_main.get(stage), chapter.gap_after.get(stage, [])
        return self._tables.next_main.get(stage), self._tables.gap_after.get(stage, [])

    # Saves a story stage as finished, gives its rewards and sends what it unlocks.
    def finish(self, stage: int) -> None:
        self.grant_rewards(stage, state_store.mark_node_finished(self._player.account_id, stage))
        next_stage, story_stages = self._unlocked_after(stage)
        opened = [{"node_id": stage, "state": node_states.FINISHED}]
        if next_stage:
            opened.append({"node_id": next_stage, "state": node_states.UNLOCKED})
        opened.extend({"node_id": other, "state": node_states.UNLOCKED} for other in story_stages)
        self.push_unlock({"nodes": opened})
        self.push_save({"node_id": stage, "result_list": [], "max_node_id": stage})

    # The game reports that a story-only stage's scene has played.
    def _on_play_story(self, request: Request) -> None:
        stage = request.body.get("node_id") if request.body else None
        self._player.reply(request, {"errcode": OK})
        self._player.log(f"[gate] c2gs_chapter_node_play_story node_id={stage}")
        if stage and self._player.account_id:
            self.finish(stage)

    # Side chapters

    # The fight server moves a side chapter run to another of its story stages.
    def enter_side_stage(self, stage: int) -> None:
        row = storychap.NODES.get(stage)
        if row is None or not self._run.side_active:
            return
        self._run.node_id = stage
        self._run.trial_point_id = row["point_id"]
        self._run.trial_floor = row["floor_idx"]
        if self._player.account_id:
            state_store.set_active_run(self._player.account_id, SIDE_RUN, "point", row["point_id"], stage)
        self._player.log(f"[gate] story chapter run: current node -> {stage} ({row['tag']})")
        try:
            self._services.push_progress(storychap.CHAPTERS[row["point_id"]]["tower_id"])
        except Exception as error:
            self._player.log(f"[gate] story chapter node-transition tower_progress push failed: {error}")
