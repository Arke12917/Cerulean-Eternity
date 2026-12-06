# The hub buildings on the game server: their messages, rewards and pushes.

import threading
from typing import Callable, NamedTuple, Optional

import clock
import state_store
from core import awards, item_ids
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.achievements import rules as achievement_rules
from features.buildings import commissions, data, rules

# The "refused" answer. Only 0 is in the game's error table, so the game shows no message.
REFUSED = 1
# Seconds before the Field Station is resent after a claim, so that the reward window comes first on screen.
CLAIM_REFRESH_DELAY = 1.5
# Achievement condition types the buildings move:
CHEST_ACHIEVEMENT = 1143         # chapter chests opened
CLUE_ACHIEVEMENT = 1151          # clues received
PRODUCTION_ACHIEVEMENT = 1152    # Trade Station output
# The achievement count of one material's production, completed with the material id.
PRODUCTION_COUNTER = "factory_%d"


# What the buildings use of other features.
class BuildingServices(NamedTuple):
    seer_level: Callable                 # the player's Seer level, which upgrades can require
    grant_items: Callable                # gives reward items and shows them
    push_resources: Callable             # resends currency amounts
    push_resource: Callable              # resends one currency by item id
    push_items: Callable                 # (item ids): resends those bag entries
    push_experience_task: Callable       # (task id): shows an Experience task that opened
    push_chest_list: Callable            # resends the opened chapter chests
    push_achievement_progress: Callable  # (condition types): re-checks and sends those achievements
    count_commission: Callable           # counts a finished commission for the battle pass
    still_connected: Callable            # whether this player is still online and logged in


# One player's buildings.
class Buildings:
    # `player` is the connection; `services` is what the buildings use of others.
    def __init__(self, player: Connection, services: BuildingServices) -> None:
        self._player = player        # the connection these belong to
        self._services = services    # levels, rewards, pushes and counts

    # Tells `router` which messages are the buildings', so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_building_up_level", self._on_upgrade)
        router.add("c2gs_building_adventure_accept_task", self._on_accept)
        router.add("c2gs_building_adventure_batch_accept_task", self._on_accept_many)
        router.add("c2gs_building_adventure_gain_task_reward", self._on_claim)
        router.add("c2gs_building_batch_adventure_gain_task_reward", self._on_claim_all)
        router.add("c2gs_building_adventure_task_flush", self._on_reroll)
        router.add("c2gs_building_factory_working", self._on_produce)
        router.add("c2gs_building_factory_fast", self._on_speed_up)
        router.add("c2gs_building_factory_gain_award", self._on_collect)
        router.add("c2gs_building_factory_change_material", self._on_change_material)
        router.add("c2gs_item_recover_time", self._on_recover)

    # Pushes and what other features ask

    # Sends every building with the met upgrade conditions, at login and each new day. An error is only logged.
    def push_list(self) -> None:
        try:
            levels = rules.levels_of(self._player.account_id)
            buildings = [self._building(kind, level) for kind, level in sorted(levels.items()) if level > 0]
            conditions = sorted(rules.met_conditions(self._player.account_id, self._services.seer_level))
            self._player.push("gs2c_building_list", {"building_list": buildings, "condition_list": conditions})
            self._player.log(f"[gate] pushed gs2c_building_list ({len(buildings)} buildings: "
                             f"{[(b['type'], b['level']) for b in buildings]}, "
                             f"{len(conditions)} satisfied conditions: {conditions})")
        except Exception as error:
            self._player.log(f"[gate] push building_list failed: {error}")

    # Sends the account's clues. An error is only logged.
    def push_clue_list(self) -> None:
        try:
            account_id = self._player.account_id
            clues = state_store.get_building_clues(account_id) if account_id else []
            rows = [{"id": c["id"], "uuid": c["uuid"], "expire_time": c["expire_time"]} for c in clues]
            self._player.push("gs2c_building_clue_list", {"clues": rows})
            self._player.log(f"[gate] pushed gs2c_building_clue_list ({len(rows)} clues)")
        except Exception as error:
            self._player.log(f"[gate] push building_clue_list failed: {error}")

    # Commissions of a type counted as finished, for achievements.
    def finished_commissions(self, commission_type: int) -> int:
        return commissions.finished_count(self._player.account_id, commission_type)

    # Every building task for the full task list.
    def task_entries(self) -> list:
        return rules.task_entries(self._player.account_id)

    # Claims building tasks named in the task screen's claim message. Returns ({item: count}, claimed ids).
    def claim_tasks(self, task_ids: list) -> tuple[dict, list]:
        return rules.claim_tasks(self._player.account_id, task_ids)

    # Upgrades

    # Upgrades a building by one level, paying its cost; newly met conditions are sent after the answer.
    def _on_upgrade(self, request: Request) -> None:
        account_id = self._player.account_id
        building = request.body.get("type")
        level = rules.levels_of(account_id).get(building, 0) + 1
        row = rules.upgrade_row(building, level)
        before = rules.met_conditions(account_id, self._services.seer_level) if account_id else set()
        error_number = OK
        if not row:
            error_number = REFUSED
            self._player.log(f"[gate] {request.name}: no level {level} config for building {building}")
        elif account_id:
            reason = rules.upgrade_refusal(account_id, row, self._services.seer_level)
            if reason:
                error_number = REFUSED
                self._player.log(f"[gate] {request.name} REFUSED type={building} -> lv{level}: {reason}")
            else:
                rules.upgrade(account_id, building, level, row)
                self._player.log(f"[gate] {request.name} OK type={building} -> lv{level}")
        self._player.reply(request, {"errcode": error_number})
        if error_number != OK or not account_id:
            return
        self._push_building(building)
        cost_item = row.get("cost_item")
        if cost_item:
            if cost_item <= item_ids.LAST_CURRENCY_ID:
                self._services.push_resource(cost_item)
            self._services.push_items([cost_item])
        for condition_id in sorted(rules.met_conditions(account_id, self._services.seer_level) - before):
            self._push_condition(condition_id)

    # Commissions

    # Sends characters on one commission.
    def _on_accept(self, request: Request) -> None:
        reason = self._accept(request.body) if self._player.account_id else None
        if reason:
            self._player.log(f"[gate] {request.name} REFUSED: {reason}")
        self._answer_and_push(request, REFUSED if reason else OK, data.FIELD_STATION)

    # Sends several commissions at once. The answer is always "success"; refused ones are only logged.
    def _on_accept_many(self, request: Request) -> None:
        if self._player.account_id:
            for wanted in request.body.get("task_list") or []:
                reason = self._accept(wanted)
                if reason:
                    self._player.log(f"[gate] {request.name}: one entry refused: {reason}")
        self._answer_and_push(request, OK, data.FIELD_STATION)

    # Claims one finished commission; the Field Station is resent a little later.
    def _on_claim(self, request: Request) -> None:
        commission_type, index = request.body.get("type"), request.body.get("index")
        error_number = OK
        if self._player.account_id:
            reason, granted, _task, _clue = self._claim(commission_type, index)
            if reason:
                error_number = REFUSED
                self._player.log(f"[gate] {request.name} REFUSED: {reason}")
            else:
                self._player.log(f"[gate] {request.name} OK type={commission_type} index={index} granted={granted}")
        self._player.reply(request, {"errcode": error_number})
        if error_number == OK and self._player.account_id:
            self._push_building_later(data.FIELD_STATION)

    # Claims every finished commission; the answer lists them.
    def _on_claim_all(self, request: Request) -> None:
        claimed = []
        if self._player.account_id:
            for commission_type in sorted(data.COMMISSION_TYPES):
                saved = commissions.lists(self._player.account_id, commission_type)
                for index in [t["index"] for t in saved["current"] if t["state"] == commissions.UNDER_WAY]:
                    reason, granted, task, clue = self._claim(commission_type, index)
                    if reason:
                        self._player.log(f"[gate] {request.name}: type={commission_type} index={index} refused: {reason}")
                    elif task:
                        claimed.append(commissions.claimed_entry(task, commission_type, granted, clue))
        self._player.reply(request, {"errcode": OK, "task_list": claimed})
        if self._player.account_id:
            self._push_building_later(data.FIELD_STATION)

    # Swaps an offered commission for another: the first swap is free, then each costs Tower Sand.
    def _on_reroll(self, request: Request) -> None:
        account_id = self._player.account_id
        commission_type, index = request.body.get("type"), request.body.get("index")
        error_number = self._reroll(request.name, commission_type, index) if account_id else OK
        self._player.reply(request, {"errcode": error_number})
        if error_number == OK and account_id:
            self._push_building(data.FIELD_STATION)
            self._services.push_resources()

    # Trade Station

    # Starts producing a material in a slot.
    def _on_produce(self, request: Request) -> None:
        self._set_material(request, request.body.get("id"), request.body.get("material_id"),
                           "OK slot={slot} material={material}", log_level_refusal=True)

    # Changes what a slot produces, which starts it over.
    def _on_change_material(self, request: Request) -> None:
        self._set_material(request, request.body.get("id"), request.body.get("material_id"),
                           "OK slot={slot} -> material {material}", log_level_refusal=False)

    # Skips production time, paid in Tower Sand.
    def _on_speed_up(self, request: Request) -> None:
        account_id = self._player.account_id
        slot_id = request.body.get("id")
        count = int(request.body.get("fast_count") or 0)
        slot, material = self._slot(slot_id)
        error_number = OK
        if not slot or not material or count <= 0:
            error_number = REFUSED
        elif account_id:
            cost = data.SPEEDUP_COST * count
            owned = state_store.get_res_amounts(account_id).get(data.SPEEDUP_ITEM_ID, 0)
            if owned < cost:
                error_number = REFUSED
                self._player.log(f"[gate] {request.name} REFUSED: need {cost}x item {data.SPEEDUP_ITEM_ID}, has {owned}")
            else:
                state_store.add_res_amount(account_id, data.SPEEDUP_ITEM_ID, -cost)
                seconds = rules.speedup_seconds(material, count)
                state_store.add_factory_fast_seconds(account_id, slot_id, seconds)
                self._player.log(f"[gate] {request.name} OK slot={slot_id} +{count} (+{seconds}s), spent {cost}x "
                                 f"item {data.SPEEDUP_ITEM_ID}")
        self._player.reply(request, {"errcode": error_number})
        if error_number == OK and account_id:
            self._push_building(data.TRADE_STATION)
            self._services.push_resources()

    # Takes what a slot has produced and starts it over.
    def _on_collect(self, request: Request) -> None:
        account_id = self._player.account_id
        slot_id = request.body.get("id")
        slot, material = self._slot(slot_id)
        error_number = OK
        if not slot or not material:
            error_number = REFUSED
        elif account_id:
            elapsed = int(clock.time()) - int(slot["start_time"])
            count = rules.produced(material, elapsed)
            if count <= 0:
                error_number = REFUSED
                self._player.log(f"[gate] {request.name} REFUSED: slot {slot_id} has nothing ready yet ({elapsed}s elapsed)")
            else:
                made = slot["material_id"]
                self._services.grant_items([(made, count)])
                achievement_rules.bump(account_id, PRODUCTION_COUNTER % made, count)
                self._services.push_achievement_progress({PRODUCTION_ACHIEVEMENT})
                state_store.set_factory_slot(account_id, slot_id, made, int(clock.time()))
                self._player.log(f"[gate] {request.name} OK slot={slot_id} material={made} x{count}")
        self._answer_and_push(request, error_number, data.TRADE_STATION)

    # Clarity

    # Adds recovered Clarity and answers when it was counted to; other items are answered "now".
    def _on_recover(self, request: Request) -> None:
        item_id = request.body.get("id")
        last = int(clock.time())
        if item_id == data.CLARITY and self._player.account_id:
            units, last, capacity, amount = rules.recover_clarity(self._player.account_id, int(clock.time()))
            if units > 0:
                self._services.push_resources()
            self._player.log(f"[gate] {request.name} item={item_id} granted={units} cap={capacity} cur={amount}")
        self._player.reply(request, {"errcode": OK, "last_recover_time": last})

    # Helpers

    # Accepts the commission described by one request entry. Returns why it was refused, or None.
    def _accept(self, wanted: dict) -> Optional[str]:
        characters = [row.get("buddy_id") for row in (wanted.get("buddy_list") or [])]
        return commissions.accept(self._player.account_id, wanted.get("type"), wanted.get("index"), characters,
                                  wanted.get("using_clue_ids") or [], wanted.get("target_clue_id") or 0,
                                  clues_used=self._push_clue_delete)

    # Claims a commission, gives its items and counts it.
    # Returns (refusal, items given, the claimed commission, the clue it dropped or 0).
    def _claim(self, commission_type, index) -> tuple:
        dropped: list = []

        # Remembers the clue that drops, besides sending it, for the claim-all summary.
        def clue_found(clue_id: int, uuid: int, expires: int) -> None:
            dropped.append(clue_id)
            self._clue_found(clue_id, uuid, expires)

        events = commissions.ClaimEvents(chest_opened=self._chest_opened, clue_found=clue_found, task_unlocked=self._task_unlocked)
        reason, items, task = commissions.claim(self._player.account_id, commission_type, index, events, self._player.log)
        if reason:
            return reason, [], None, 0
        granted = []
        if items:
            source = awards.FROM_CHEST_COMMISSION if commission_type == commissions.CHEST else awards.FROM_COMMISSION
            granted = self._services.grant_items(items, source_system_id=source)
        self._services.count_commission()
        return None, granted, task, dropped[0] if dropped else 0

    # A chest commission opened a chapter chest.
    def _chest_opened(self, _chest_id: int) -> None:
        self._services.push_chest_list()
        self._services.push_achievement_progress({CHEST_ACHIEVEMENT})

    # A claim dropped a new clue.
    def _clue_found(self, clue_id: int, uuid: int, expires: int) -> None:
        self._push_clue(clue_id, uuid, expires)
        self._services.push_achievement_progress({CLUE_ACHIEVEMENT})

    # A bird commission opened the next Experience task.
    def _task_unlocked(self, experience_task: int, commission_id: int) -> None:
        self._services.push_experience_task(experience_task)
        self._player.log(f"[gate] bird dispatch {commission_id} completed -> Experience task {experience_task} unlocked")

    # Makes the reroll, charging after the free ones. Returns the error number.
    def _reroll(self, name: str, commission_type, index) -> int:
        account_id = self._player.account_id
        task = commissions.find(account_id, commission_type, index)
        if not task or task["state"] != commissions.OFFERED:
            self._player.log(f"[gate] {name} REFUSED: no offered task at type={commission_type} index={index}")
            return REFUSED
        rerolls = int(task.get("flush_count", 0))
        if rerolls >= data.FREE_REROLLS:
            owned = state_store.get_res_amounts(account_id).get(data.TOWER_SAND, 0)
            if owned < data.REROLL_COST:
                self._player.log(f"[gate] {name} REFUSED: need {data.REROLL_COST}x item {data.TOWER_SAND}, has {owned}")
                return REFUSED
            state_store.add_res_amount(account_id, data.TOWER_SAND, -data.REROLL_COST)
        new_id = commissions.reroll(account_id, commission_type, index, task, rerolls)
        if new_id is not None:
            self._player.log(f"[gate] {name} OK type={commission_type} index={index} -> task {new_id}")
        return OK

    # Puts a material in a slot if the Trade Station level allows it. Only starting production logs the level reason.
    def _set_material(self, request: Request, slot_id, material_id, ok_text: str, log_level_refusal: bool) -> None:
        account_id = self._player.account_id
        level = rules.levels_of(account_id).get(data.TRADE_STATION, 0)
        refused, reason = rules.production_refusal(slot_id, material_id, level)
        if refused:
            if reason and log_level_refusal:
                self._player.log(f"[gate] {request.name} REFUSED: {reason}")
        elif account_id:
            state_store.set_factory_slot(account_id, slot_id, material_id, int(clock.time()))
            self._player.log(f"[gate] {request.name} {ok_text.format(slot=slot_id, material=material_id)}")
        self._answer_and_push(request, REFUSED if refused else OK, data.TRADE_STATION)

    # A slot's saved state and its material's data, or Nones.
    def _slot(self, slot_id: Optional[int]) -> tuple:
        account_id = self._player.account_id
        slots = state_store.get_factory_slots(account_id) if account_id else {}
        slot = slots.get(slot_id)
        return slot, data.FACTORY_MATERIALS.get(slot["material_id"]) if slot else None

    # Answers, then resends the building if the change happened.
    def _answer_and_push(self, request: Request, error_number: int, building: int) -> None:
        self._player.reply(request, {"errcode": error_number})
        if error_number == OK and self._player.account_id:
            self._push_building(building)

    # One building as the game receives it; the Field Station and Trade Station include their contents.
    def _building(self, kind: int, level: int) -> dict:
        entry = {"type": kind, "level": level, "adventure_data_list": [], "factory_list": [], "help_buddy_count": 0}
        if kind == data.FIELD_STATION and level > 0:
            entry["adventure_data_list"] = [commissions.type_entry(self._player.account_id, commission_type)
                                            for commission_type in sorted(data.COMMISSION_TYPES)]
        elif kind == data.TRADE_STATION and level > 0:
            entry["factory_list"] = rules.factory_entries(self._player.account_id)
        return entry

    # Sends one building. An error is only logged.
    def _push_building(self, kind: int) -> None:
        try:
            level = rules.levels_of(self._player.account_id).get(kind, 0)
            self._player.push("gs2c_building_update", {"building": self._building(kind, level)})
            self._player.log(f"[gate] pushed gs2c_building_update type={kind} level={level}")
        except Exception as error:
            self._player.log(f"[gate] push building_update failed: {error}")

    # Sends one building after a short delay, if the player is still there.
    def _push_building_later(self, kind: int) -> None:
        # The delayed send.
        def send() -> None:
            if self._services.still_connected():
                self._push_building(kind)
        timer = threading.Timer(CLAIM_REFRESH_DELAY, send)
        timer.daemon = True
        timer.start()

    # Tells the game an upgrade condition is now met. An error is only logged.
    def _push_condition(self, condition_id: int) -> None:
        try:
            self._player.push("gs2c_building_condition_finish", {"condition_id": condition_id})
            self._player.log(f"[gate] pushed gs2c_building_condition_finish condition_id={condition_id}")
        except Exception as error:
            self._player.log(f"[gate] push building_condition_finish failed: {error}")

    # Sends a new clue. An error is only logged.
    def _push_clue(self, clue_id: int, uuid: int, expires: int) -> None:
        try:
            self._player.push("gs2c_building_clue_update", {"clue": {"id": clue_id, "uuid": uuid, "expire_time": expires}})
        except Exception as error:
            self._player.log(f"[gate] push building_clue_update failed: {error}")

    # Removes used clues from the game. An error is only logged.
    def _push_clue_delete(self, uuids: list) -> None:
        try:
            self._player.push("gs2c_building_clue_delete", {"clue_list": list(uuids)})
        except Exception as error:
            self._player.log(f"[gate] push building_clue_delete failed: {error}")
