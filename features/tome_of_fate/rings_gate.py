# Tome of Fate's ring list on the game server: floors cleared, destiny levels and chests, blessings and the shop.

from typing import Callable, NamedTuple, Optional

import state_store
from core import awards
from core.connection import Connection
from core.router import Request, Router
from features.tome_of_fate import chests, data, rings


# What the ring screens need from the rest of the server.
class RingServices(NamedTuple):
    grant_items: Callable       # gives items and shows them
    grant_marks: Callable       # gives Ancient Marks
    known_marks: object         # the Ancient Marks this version of the game has
    push_resources: Callable    # sends the currencies
    push_resource: Callable     # sends one currency's new amount
    count_week: Callable        # counts an action towards the weekly tasks


# One player's ring screens.
class TomeRings:
    # `player` is the connection; `services` reaches items and weekly tasks.
    def __init__(self, player: Connection, services: RingServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # the rest of the server
        self._floors_passed = 0      # floors cleared in the current run, which its destiny levels count

    # Tells `router` which messages are the ring screens', so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_curse_ring_unlock", self._on_blessing)
        router.add("c2gs_curse_ring_shop_buy", self._on_shop_buy)
        router.add("c2gs_get_curse_desnity_level_award", self._on_destiny_chests)
        router.add("c2gs_activity_curse_select_drop", self._on_select_drop)

    # Pushes. Errors reach the caller.

    # Sends the ring list, floor records and destiny levels.
    def push_list(self) -> None:
        if not self._player.account_id:
            return
        self._player.push("gs2c_activity_curse_list", rings.ring_list(self._player.account_id))
        self.push_floor_records()
        self.push_destiny_levels()

    # Sends the most floors cleared in each ring tower.
    def push_floor_records(self) -> None:
        if self._player.account_id:
            self._player.push("gs2c_tower_history_floor",
                              {"history_max_floor": rings.best_floors(self._player.account_id)})

    # Sends the destiny level of each destiny group.
    def push_destiny_levels(self) -> None:
        if not self._player.account_id:
            return
        levels = state_store.get_curse_destiny_levels(self._player.account_id)
        self._player.push("gs2c_activity_curse_destiny_level",
                          {"destiny_level": [{"type": group, "level": level} for group, level in sorted(levels.items())]})

    # Sends one ring's progress and its destiny level.
    def _push_ring(self, ring: int, progress: dict, levels: dict) -> None:
        self._player.push("gs2c_activity_curse_update", {"curse_data": rings.ring_entry(ring, progress, levels)})

    # Called as a run goes on

    # Records floors cleared in a run, and updates the ring if that is a new best.
    def record_floors_passed(self, stage: int, floors: int) -> None:
        info = data.STAGES.get(stage)
        if not info or not self._player.account_id or int(floors) < 1:
            return
        self._floors_passed = int(floors)
        saved, changed = state_store.record_curse_ring_pass(self._player.account_id, info["config_id"], floors)
        if changed:
            self._push_ring(info["config_id"], saved, state_store.get_curse_destiny_levels(self._player.account_id))
            self.push_floor_records()
            self._player.log(f"[gate] CURSE_RING ring {info['config_id']} (point {stage}): "
                             f"{saved['pass_flooridx']}/{len(info['floors'])} floors cleared")

    # Adds the destiny levels for the floors cleared in the run that just ended on `stage`.
    def settle_run(self, stage: int) -> None:
        floors, self._floors_passed = self._floors_passed, 0
        info = data.STAGES.get(stage)
        account_id = self._player.account_id
        if (not info or not account_id or floors < 1 or info.get("destiny_type") is None
                or not info.get("max_destiny_level") or not info.get("destiny_level_drop")):
            return
        gain = rings.destiny_gain(floors)
        if gain <= 0:
            return
        level = state_store.add_curse_destiny_level(account_id, info["destiny_type"], gain, info["max_destiny_level"])
        self.push_destiny_levels()
        progress = rings.saved_progress(account_id, info["config_id"])
        self._push_ring(info["config_id"], progress, state_store.get_curse_destiny_levels(account_id))
        self._player.log(f"[gate] CURSE_RING destiny: +{gain} from {floors} floor(s) -> level {level} "
                         f"(max {info['max_destiny_level']}) for ring group type {info['destiny_type']}")

    # Gives this week's Keys of Karma if not given yet.
    def recover_keys(self) -> None:
        if not self._player.account_id:
            return
        text = rings.recover_keys(self._player.account_id)
        if text:
            self._player.log(f"[gate] {text}")

    # Whether an exchange for Keys of Karma would take the player over the holding limit.
    def over_key_limit(self, exchange: dict, times: int) -> bool:
        if int(exchange["target_id"]) != data.KARMA_KEY_ITEM:
            return False
        self.recover_keys()
        return rings.keys_held(self._player.account_id) + int(exchange["count"]) * times > data.KARMA_KEY_LIMIT

    # Opens a quick clear's chests, one per key it cost. Marks that cannot be kept are left out.
    # Returns the {item: count} received.
    def open_quick_chests(self, info: dict, rolls: int) -> dict:
        account_id = self._player.account_id
        ring = data.DESTINY_RINGS.get(info["config_id"])
        if not account_id or not ring or not ring["drop"] or rolls < 1:
            return {}
        layer, chosen = chests.layer_for(account_id, ring)
        if layer is None:
            self._player.log(f"[gate] CURSE_RING quick fight chest: no drop option picked for select group "
                             f"{ring['drop']} (picked {chosen}); nothing dropped")
            return {}
        haul = chests.roll(layer, rolls)
        unknown, lost = chests.fit_marks(account_id, haul, self._services.known_marks)
        for item in unknown:
            self._player.log(f"[gate] CURSE_RING quick fight chest: mark {item} is not in this build's mark table, dropped")
        if lost:
            self._player.log(f"[gate] CURSE_RING quick fight chest: the mark bag is full; {lost} marks are dropped")
        self._give(haul)
        self._player.log(f"[gate] CURSE_RING quick fight chest: {rolls} roll(s) of drop layer {layer} -> {haul}")
        self._services.count_week(rolls)
        return {item: count for item, count in haul.items() if count > 0}

    # Gives a chest haul: ordinary items first, then Ancient Marks with their reward window.
    def _give(self, haul: dict) -> None:
        plain, marks = chests.plain_items(haul), chests.marks_in(haul)
        if plain:
            self._services.grant_items(plain)
        if marks:
            self._services.grant_marks(marks)
            self._player.push("gs2c_award_record", {"award_list": [awards.entry(mark, 1) for mark in marks],
                                                    "source_system_id": awards.NO_SOURCE})

    # Messages

    # Turns destiny levels into chests. Returns the answer.
    def _open_destiny_chests(self, stage: Optional[int], levels: Optional[int]) -> int:
        account_id = self._player.account_id
        info = data.STAGES.get(int(stage or 0))
        ring = data.DESTINY_RINGS.get(info["config_id"]) if info else None
        levels = int(levels or 0)
        group = info.get("destiny_type") if info else None
        if not account_id or not ring or group is None or levels < 1 or not ring["drop"]:
            return data.BAD_REQUEST
        self.recover_keys()
        held = state_store.get_curse_destiny_levels(account_id).get(group, 0)
        if held < levels:
            return data.NOT_ENOUGH
        layer, _chosen = chests.layer_for(account_id, ring)
        if layer is None:
            return data.BAD_REQUEST
        cost_item, cost = ring["cost_item"], ring["cost_count"] * levels
        if cost_item and state_store.get_res_amounts(account_id).get(cost_item, 0) < cost:
            return data.NOT_ENOUGH
        haul = chests.roll(layer, levels)
        if len(state_store.get_puzzles(account_id)) + len(chests.marks_in(haul)) > data.MARK_BAG_LIMIT:
            return data.BAD_REQUEST
        if cost_item and cost:
            state_store.add_res_amount(account_id, cost_item, -cost)
            self._services.push_resources()
            self._services.push_resource(cost_item)
        left = state_store.add_curse_destiny_level(account_id, group, -levels, ring["max_level"])
        self._give(haul)
        self.push_destiny_levels()
        progress = rings.saved_progress(account_id, info["config_id"])
        self._push_ring(info["config_id"], progress, state_store.get_curse_destiny_levels(account_id))
        self._player.log(f"[gate] CURSE_RING destiny chests: released {levels} level(s) of type {group} "
                         f"({held} -> {left}), cost {cost}x item {cost_item}, drop layer {layer} -> {haul}")
        self._services.count_week(levels)
        return 0

    # Opens destiny chests.
    def _on_destiny_chests(self, request: Request) -> None:
        body = request.body or {}
        answer = self._open_destiny_chests(body.get("curse_episode"), body.get("grade"))
        self._player.reply(request, {"errcode": answer})

    # Picks a ring's drop.
    def _on_select_drop(self, request: Request) -> None:
        answer, text = rings.select_drop(self._player.account_id, (request.body or {}).get("curse_drop_data") or {})
        if text:
            self._player.log(f"[gate] {text}")
        self._player.reply(request, {"errcode": answer})

    # Unlocks a blessing and sends the new amount.
    def _on_blessing(self, request: Request) -> None:
        answer, text = rings.buy_blessing(self._player.account_id, (request.body or {}).get("bless_id"))
        if answer == 0:
            self._services.push_resources()
            self._services.push_resource(data.BLESSING_ITEM)
        if text:
            self._player.log(f"[gate] {text}")
        self._player.reply(request, {"errcode": answer})

    # Buys from the contribution shop: sends the new amount, then gives the goods.
    def _on_shop_buy(self, request: Request) -> None:
        body = request.body or {}
        answer, cost, bought = rings.buy_contribution(self._player.account_id, body.get("good_id"), body.get("good_num"))
        if bought:
            self._services.push_resources()
            self._services.push_resource(data.CONTRIBUTION_ITEM)
            self._services.grant_items([bought])
            self._player.log(f"[gate] curse contribute shop good {body.get('good_id')} x{body.get('good_num')} "
                             f"bought for {cost} of item {data.CONTRIBUTION_ITEM}")
        self._player.reply(request, {"errcode": answer})
