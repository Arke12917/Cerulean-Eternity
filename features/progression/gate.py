# Character and weapon progression on the game server.
# Refused character upgrades (breakthrough, talent, skill) are answered "refused" and the screen's data is resent.
# Other refused upgrades get no answer, and a failure is only logged (on the list of things to fix).

from typing import Callable, NamedTuple, Optional

import state_store
from core import awards, item_ids
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.progression import characters, data, weapons

# The "refused" answer of a refused character upgrade (only 0 is in the game's error table, so no message is shown).
REFUSED = 1


# What progression uses of other features. The push functions resend game data the upgrades change.
class ProgressionServices(NamedTuple):
    weapon_catalog: dict               # weapon item id -> its game data (quality)
    single_push: bool                  # resend only what changed (the normal way) instead of whole lists
    push_character: Callable           # (character): one character's full data
    push_character_update: Callable    # (character): one character's changed numbers
    push_characters: Callable          # every character
    push_weapon: Callable              # (weapon uuid): one weapon's full data
    push_weapon_update: Callable       # (weapon uuid): one weapon's changed numbers
    push_weapons: Callable             # every weapon
    push_bag: Callable                 # the whole bag
    push_items: Callable               # (item ids): those bag entries
    push_resources: Callable           # currency amounts
    push_resource: Callable            # (item id): one currency
    grant_items: Callable              # gives reward items and shows them
    sync_achievements: Callable        # checks for newly completed achievements


# One player's upgrades.
class Progression:
    # `player` is the connection; `services` is what upgrades use of others.
    def __init__(self, player: Connection, services: ProgressionServices) -> None:
        self._player = player        # the connection these belong to
        self._services = services    # catalogs and pushes

    # Tells `router` which messages are progression's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_buddy_upgrade", self._guarded("buddy_upgrade", self._on_level_character))
        router.add("c2gs_buddy_break", self._guarded("buddy_break", self._on_break_character))
        router.add("c2gs_buddy_advance", self._guarded("buddy_advance", self._on_potential))
        router.add("c2gs_buddy_talent_up_level", self._guarded("buddy_talent_up_level", self._on_talent))
        router.add("c2gs_buddy_skill_upgrade", self._guarded("buddy_skill_upgrade", self._on_skill))
        router.add("c2gs_buddy_get_favor_level_award", self._on_affection)
        router.add("c2gs_equip_upgrade", self._guarded("equip_upgrade", self._on_level_weapon))
        router.add("c2gs_equip_break", self._guarded("equip_break", self._on_break_weapon))
        router.add("c2gs_equip_advance", self._guarded("equip_advance", self._on_sync))
        router.add("c2gs_equip_advance_list", self._guarded("equip_advance_list", self._on_sync_many))
        router.add("c2gs_reshape_equip", self._guarded("reshape_equip", self._on_reforge))
        router.add("c2gs_decompose_equip", self._guarded("decompose_equip", self._on_salvage))
        router.add("c2gs_wear_equip", self._guarded("wear_equip", self._on_equip))
        router.add("c2gs_equip_lock", self._guarded("equip_lock", self._on_lock))

    # Characters

    # Spends experience books on a character; the answer comes first here.
    def _on_level_character(self, request: Request) -> None:
        character, cost = request.body.get("id"), request.body.get("cost") or []
        if not self._is_character_id(character, request.name):
            return
        result = characters.upgrade(self._player.account_id, character, cost)
        self._player.reply(request, {"errcode": OK, "id": character, "oldlv": result["old_level"], "newlv": result["level"]})
        if self._services.single_push:
            self._push_spent([item.get("id") for item in cost])
            self._services.sync_achievements()
        else:
            self._services.push_bag()
            self._services.push_characters()
        self._services.push_character(character)
        self._player.log(f"[gate] {request.name} buddy_id={character} lv {result['old_level']}->{result['level']} "
                         f"(spent {result['gained']} xp this call, {result['kept']} banked toward next level, "
                         f"break_lv={result['break_lv']} cap={result['cap']}) cost={cost} (bag items consumed)")

    # A character breakthrough.
    def _on_break_character(self, request: Request) -> None:
        character = request.body.get("id")
        if not self._is_character_id(character, request.name):
            return
        refusal, result = characters.breakthrough(self._player.account_id, character)
        if refusal:
            self._refuse_upgrade(request, character, f"buddy_break REFUSED buddy_id={character}: {refusal}")
            return
        self._push_costs(result["items"])
        self._services.push_resources()
        self._services.push_character_update(character)
        # In this answer "oldlv" and "newlv" are the breakthrough numbers, not character levels.
        self._player.reply(request, {"errcode": OK, "id": character, "oldlv": result["old_break"],
                                     "newlv": result["break_lv"], "award_list": []})
        self._player.log(f"[gate] {request.name} buddy_id={character} break_lv {result['old_break']}->{result['break_lv']} "
                         f"lv {result['old_level']}->{result['level']} spent {result['spent']}")

    # A potential upgrade; a missing item is answered "refused".
    def _on_potential(self, request: Request) -> None:
        character = request.body.get("id")
        if not self._is_character_id(character, request.name):
            return
        refusal, answered, result = characters.raise_potential(self._player.account_id, character)
        if refusal:
            self._refused(f"buddy_advance REFUSED buddy_id={character}: {refusal}")
            if answered:
                self._player.reply(request, {"errcode": REFUSED})
            return
        item = result["item"]
        self._services.push_character_update(character)
        left = int((state_store.get_bag_items(self._player.account_id).get(item) or {}).get("count", 0))
        if not self._services.single_push or left <= 0:    # a used-up item must leave the bag
            self._services.push_bag()
        self._services.push_items([item])
        self._player.reply(request, {"errcode": OK})
        self._player.log(f"[gate] {request.name} buddy_id={character} advance -> {result['advance']} "
                         f"(consumed item{item}x{result['count']}, cap={result['cap']})")

    # A talent upgrade.
    def _on_talent(self, request: Request) -> None:
        character = request.body.get("buddy_id")
        if not self._is_character_id(character, request.name):
            return
        refusal, talent = characters.raise_talent(self._player.account_id, character)
        if refusal:
            self._refuse_upgrade(request, character, f"buddy_talent_up_level REFUSED buddy_id={character}: {refusal}")
            return
        self._services.push_character_update(character)
        self._player.reply(request, {"errcode": OK})
        self._player.log(f"[gate] {request.name} buddy_id={character} talent_lv -> {talent}")

    # A skill upgrade.
    def _on_skill(self, request: Request) -> None:
        character, skill = request.body.get("id"), request.body.get("sk_id")
        if not self._is_character_id(character, request.name):
            return
        refusal, result = characters.raise_skill(self._player.account_id, character, skill)
        if refusal:
            self._refuse_upgrade(request, character, f"buddy_skill_upgrade REFUSED buddy_id={character} skill_id={skill}: {refusal}")
            return
        self._push_costs(result["items"])
        self._services.push_resources()
        self._services.push_character_update(character)
        self._player.reply(request, {"errcode": OK})
        self._player.log(f"[gate] {request.name} buddy_id={character} skill_id={skill} lv -> {result['level']} "
                         f"(trained maximum {result['cap']}) spent coin={result['coins']} items={result['spent']}")

    # Claims the affection rewards of every reached level. Always answers, with the claimed level.
    def _on_affection(self, request: Request) -> None:
        character = (request.body or {}).get("buddy_id")
        level = 1    # answered if the claim fails
        try:
            claimed, reached, rewards = characters.claim_affection(self._player.account_id, character)
            level = max(claimed, reached)
            if reached > claimed:
                self._services.push_character(character)
                if rewards:
                    self._services.grant_items(list(rewards.items()), source_system_id=awards.NO_SOURCE)
                self._player.log(f"[gate] {request.name} buddy={character} claimed levels {claimed + 1}..{reached}, "
                                 f"awards={rewards}")
            else:
                self._player.log(f"[gate] {request.name} buddy={character} -- nothing unclaimed "
                                 f"(done_lv={claimed} reach_lv={reached})")
        except Exception as error:
            self._player.log(f"[gate] {request.name} failed: {error}")
        self._player.reply(request, {"errcode": OK, "gained_favor_award_level": level})

    # Weapons

    # Spends experience books on a weapon; the answer comes first here.
    def _on_level_weapon(self, request: Request) -> None:
        uuid, cost = request.body.get("uuid"), request.body.get("cost") or []
        result = weapons.upgrade(self._player.account_id, uuid, cost)
        if result is None:
            self._refused(f"equip_upgrade: unknown instance_id={uuid}")
            return
        self._player.reply(request, {"errcode": OK, "uuid": uuid, "oldlv": result["old_level"], "newlv": result["level"]})
        if self._services.single_push:
            self._push_spent([item.get("id") for item in cost])
            self._services.push_weapon(uuid)
        else:
            self._services.push_bag()
            self._services.push_weapons()
        self._player.log(f"[gate] {request.name} instance={uuid} lv {result['old_level']}->{result['level']} "
                         f"(spent {result['gained']} xp, {result['kept']} banked, break_lv={result['break_lv']} "
                         f"cap={result['cap']}) cost={cost} (bag items consumed)")

    # A weapon breakthrough.
    def _on_break_weapon(self, request: Request) -> None:
        uuid = request.body.get("uuid")
        weapon = self._weapon(uuid, "equip_break")
        if weapon is None:
            return
        refusal, result = weapons.breakthrough(self._player.account_id, uuid, weapon, self._services.weapon_catalog)
        if refusal:
            self._refused(f"equip_break REFUSED instance={uuid}: {refusal}")
            return
        self._push_costs([result["item"]])
        self._services.push_resources()
        self._services.push_weapon_update(uuid)
        self._player.reply(request, {"errcode": OK, "uuid": uuid})
        self._player.log(f"[gate] {request.name} instance={uuid} quality={result['quality']} break_lv -> "
                         f"{result['break_lv']} (cap={result['cap']}) lv {weapon['lv']}->{result['level']} "
                         f"spent {result['spent']}")

    # Synchronizing with one copy and/or synchronization items.
    def _on_sync(self, request: Request) -> None:
        uuid, copy_uuid = request.body.get("uuid"), request.body.get("cost_equip_uuid")
        weapon = self._weapon(uuid, "equip_advance")
        if weapon is None:
            return
        count = request.body.get("cost_item_count") or 0
        refusal, result = weapons.synchronize(self._player.account_id, uuid, weapon, copy_uuid, count,
                                              self._services.weapon_catalog)
        if refusal:
            self._refused(f"equip_advance REFUSED instance={uuid}: {refusal}")
            return
        self._push_paid_sync_item(result["paid_item"])
        if self._services.single_push and not result["deleted"]:
            self._push_spent([result["paid_item"]] if result["paid_item"] else [])
            self._services.push_weapon(uuid)
        else:
            self._services.push_bag()
            self._services.push_weapons()
        self._player.reply(request, {"errcode": OK, "uuid": uuid})
        self._player.log(f"[gate] {request.name} instance={uuid} quality={result['quality']} advance -> "
                         f"{result['level']} (cap={result['cap']}, +{result['gained']}) consumed "
                         f"cost_equip_uuid={copy_uuid} deleted={result['deleted']}")

    # Synchronizing with several copies and/or synchronization items.
    def _on_sync_many(self, request: Request) -> None:
        uuid, copies = request.body.get("uuid"), request.body.get("cost_equip_uuid_list") or []
        weapon = self._weapon(uuid, "equip_advance_list")
        if weapon is None:
            return
        count = request.body.get("cost_item_count") or 0
        refusal, result = weapons.synchronize_many(self._player.account_id, uuid, weapon, copies, count,
                                                   self._services.weapon_catalog)
        if refusal:
            self._refused(f"equip_advance_list REFUSED instance={uuid}: {refusal}")
            return
        self._push_paid_sync_item(result["paid_item"])
        self._services.push_bag()
        self._services.push_weapons()
        self._player.reply(request, {"errcode": OK, "uuid": uuid})
        self._player.log(f"[gate] {request.name} instance={uuid} quality={result['quality']} advance -> "
                         f"{result['level']} (cap={result['cap']}, +{result['gained']}) consumed={result['deleted']} "
                         f"(requested={copies}) cost_item_count={count}")

    # Reforging back to level 1 with refunds, a Guild Leader privilege.
    def _on_reforge(self, request: Request) -> None:
        uuid, privilege_id = request.body.get("uuid"), request.body.get("newbie_privilege_id")
        weapon = self._weapon(uuid, "reshape_equip")
        if weapon is None:
            return
        privilege = data.PRIVILEGES.get("weapon_reforge", {})
        if privilege_id != privilege.get("privilege_id"):
            self._refused(f"reshape_equip REFUSED instance={uuid}: unrecognized privilege_id={privilege_id}")
            return
        refund = weapons.reforge(self._player.account_id, uuid, weapon, privilege)
        self._services.push_bag()
        self._services.push_resources()
        self._services.push_weapons()
        self._player.reply(request, {"errcode": OK})
        self._show_refund(refund)
        self._player.log(f"[gate] {request.name} instance={uuid} (was lv={weapon['lv']} break_lv={weapon['break_lv']}) "
                         f"reset to lv=1/break_lv=1, advance preserved at {weapon['advance']}, refunded {refund}")

    # Salvaging weapons; with the privilege their costs come back. The answer comes first.
    def _on_salvage(self, request: Request) -> None:
        uuids = request.body.get("uuid_list") or []
        privilege = data.PRIVILEGES.get("weapon_disassembly", {})
        privileged = request.body.get("newbie_privilege_id") == privilege.get("privilege_id")
        refund, deleted = weapons.salvage(self._player.account_id, uuids, privilege if privileged else None)
        self._player.reply(request, {"errcode": OK})
        if privileged:
            self._services.push_bag()
            self._services.push_resources()
            self._show_refund(refund)
        self._services.push_weapons()
        self._player.log(f"[gate] {request.name} requested={uuids} actually_deleted={deleted} "
                         f"privilege_refund={refund if privileged else 'n/a'}")

    # Equips a weapon on the character it belongs to.
    def _on_equip(self, request: Request) -> None:
        account_id = self._player.account_id
        character, uuid = request.body.get("buddy_id"), request.body.get("equip_uuid")
        weapon = state_store.get_instance(account_id, uuid)
        if weapon is None or weapon["buddy_id"] != character:
            self._refused(f"wear_equip REFUSED: instance={uuid} does not belong to buddy_id={character}")
            return
        previous = state_store.get_equipped_instance_id(account_id, character)
        state_store.set_equipped_instance_id(account_id, character, uuid)
        if self._services.single_push:
            self._services.push_character_update(character)
            for changed in dict.fromkeys([previous, uuid]):
                if changed:
                    self._services.push_weapon(changed)
        else:
            self._services.push_characters()
            self._services.push_character(character)
            self._services.push_weapons()
        self._player.reply(request, {"errcode": OK})
        self._player.log(f"[gate] {request.name} buddy_id={character} -> instance={uuid}")

    # Locks or unlocks a weapon.
    def _on_lock(self, request: Request) -> None:
        uuid = request.body.get("uuid")
        weapon = self._weapon(uuid, "equip_lock")
        if weapon is None:
            return
        state_store.update_instance(self._player.account_id, uuid, locked=not weapon["locked"])
        self._services.push_weapon_update(uuid)
        self._player.reply(request, {"errcode": OK})
        self._player.log(f"[gate] {request.name} instance={uuid} locked -> {not weapon['locked']}")

    # Helpers

    # Wraps a handler so that a failure is only logged.
    def _guarded(self, what: str, handler: Callable) -> Callable:
        # The wrapped handler.
        def handle(request: Request) -> None:
            try:
                handler(request)
            except Exception as error:
                self._player.log(f"[gate] {what} failed: {error}")
        return handle

    # The weapon with this uuid, or None with a log line.
    def _weapon(self, uuid, what: str) -> Optional[dict]:
        weapon = state_store.get_instance(self._player.account_id, uuid)
        if weapon is None:
            self._refused(f"{what}: unknown instance_id={uuid}")
        return weapon

    # Whether `character` is a whole-number character id; a request without one is logged and refused before anything is spent.
    # An id of any other kind would be saved as a character of that name ("None"), and the account could not log in again.
    def _is_character_id(self, character, request_name: str) -> bool:
        if isinstance(character, int) and not isinstance(character, bool):
            return True
        self._refused(f"{request_name} REFUSED: the character id {character!r} is not a number")
        return False

    # Logs a refusal.
    def _refused(self, text: str) -> None:
        self._player.log(f"[gate] {text}")

    # Answers a refused character upgrade and resends the bag and the character, so a screen with old numbers corrects itself.
    # Without an answer the game waits and shows "network error" (the upgrade screens call with protect_call).
    def _refuse_upgrade(self, request: Request, character: int, text: str) -> None:
        self._refused(text)
        self._services.push_bag()
        self._services.push_resources()
        self._services.push_character(character)
        self._player.reply(request, {"errcode": REFUSED})

    # After a cost paid from the bag: only the spent entries, or the whole bag.
    def _push_costs(self, item_list: list) -> None:
        if self._services.single_push:
            self._push_spent(item_list)
        else:
            self._services.push_bag()

    # Sends the spent bag entries; the whole bag when one ran out, since an entry cannot be sent as removed.
    def _push_spent(self, item_list: list) -> None:
        spent = [item_id for item_id in dict.fromkeys(item_list) if item_id]
        if not spent:
            return
        bag = state_store.get_bag_items(self._player.account_id)
        used_up = any(i > item_ids.LAST_CURRENCY_ID and int((bag.get(i) or {}).get("count", 0)) <= 0 for i in spent)
        if used_up:
            self._services.push_bag()
            return
        self._services.push_items(spent)

    # Sends the currencies after synchronization items were paid.
    def _push_paid_sync_item(self, item_id: int) -> None:
        if item_id:
            self._services.push_resources()
            self._services.push_resource(item_id)

    # Shows refunded items in the reward window.
    def _show_refund(self, refund: dict) -> None:
        if refund:
            awards.show(self._player, [awards.entry(item_id, count) for item_id, count in refund.items() if count > 0])
