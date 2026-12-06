# The wardrobe on the game server: changing outfits and the hub screen, and sending what is owned and worn.

from features.wardrobe import outfits
import state_store
from core.confirm import OK, confirming
from core.connection import Connection
from core.router import Request, Router
from features.wardrobe import rules

# The "refused" answer. Only 0 is in the game's error table, so the game shows no message.
REFUSED = 1


# One player's wardrobe.
class Wardrobe:
    # `player` is the connection; `catalog` is the character table by id and `roster` the same rows in order.
    def __init__(self, player: Connection, catalog: dict, roster: list) -> None:
        self._player = player      # the connection this belongs to
        self._catalog = catalog    # each character's outfits
        self._roster = roster      # the order the game lists characters in

    # Tells `router` which messages are the wardrobe's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_set_buddy_spine_info", self._on_hub_character)
        router.add("c2gs_change_buddy_fashion", self._on_outfit)
        router.add("c2gs_change_equip_fashion", self._on_weapon_skin)
        router.add("c2gs_main_scene_wear_fashion", self._on_background)
        router.add("c2gs_chartlet_up", self._on_pictures)
        seen_mark = confirming(self._player, lambda body: None)    # clearing a "new" dot, which is not saved
        router.add("c2gs_read_buddy_fashion", seen_mark)
        router.add("c2gs_batch_read_buddy_fashion", seen_mark)
        router.add("c2gs_main_scene_fashion_click_red", seen_mark)

    # What other features ask

    # The outfit worn on a character, 0 if unknown.
    def worn(self, character: int) -> int:
        return rules.worn_outfit(self._player.account_id, self._catalog, character)

    # Whether every item is an outfit already owned.
    def all_owned(self, item_list: list) -> bool:
        return rules.all_owned(self._player.account_id, self._roster, item_list)

    # The picture frame pictures owned.
    def owned_pictures(self) -> list:
        return rules.owned_pictures(self._player.account_id)

    # Pushes

    # Sends new outfits: the characters they belong to, then the weapon and background lists if any are those.
    def push_new_outfits(self, item_list: list) -> None:
        kinds = {outfits.kind(item) for item in item_list}
        characters = sorted({row["id"] for row in self._roster for outfit in (row.get("all_fashions") or [])
                             if outfit in item_list})
        for character in characters:
            try:
                self.push_character_outfit(character)
            except Exception as error:
                self._player.log(f"[gate] push buddy_fashion_info failed: {error}")
        if "weapon" in kinds:
            self.push_weapon_skins()
        if "scene" in kinds:
            self.push_backgrounds()

    # Sends one character's outfits, if there is anything to send. Errors reach the caller.
    def push_character_outfit(self, character) -> None:
        entry = rules.outfit_entry(self._player.account_id, self._catalog, character)
        if entry:
            self._player.push("gs2c_buddy_fashion_info", {"buddy_fashion": entry})
            self._player.log(f"[gate] pushed gs2c_buddy_fashion_info buddy={character}")

    # Sends every character's outfits: owned characters first, then the rest. An error is only logged.
    def push_character_outfits(self) -> None:
        try:
            account_id = self._player.account_id
            owned = list(state_store.list_owned_buddy_ids(account_id))
            order = owned + [row["id"] for row in self._roster if row["id"] not in owned]
            entries = [entry for entry in (rules.outfit_entry(account_id, self._catalog, c) for c in order) if entry]
            self._player.push("gs2c_buddy_fashion_list", {"buddy_fashions": entries})
            self._player.log(f"[gate] pushed gs2c_buddy_fashion_list ({len(entries)} buddies)")
        except Exception as error:
            self._player.log(f"[gate] push buddy_fashion_list failed: {error}")

    # Sends the owned weapon outfits. An error is only logged.
    def push_weapon_skins(self) -> None:
        try:
            entries = rules.weapon_skin_entries(self._player.account_id)
            self._player.push("gs2c_equip_fashion_list", {"equip_fashions": entries})
            self._player.log(f"[gate] pushed gs2c_equip_fashion_list ({len(entries)} owned, "
                             f"{sum(1 for e in entries if e['is_wear'])} worn)")
        except Exception as error:
            self._player.log(f"[gate] push equip_fashion_list failed: {error}")

    # Sends the hub backgrounds, all marked as seen. An error is only logged.
    def push_backgrounds(self) -> None:
        try:
            owned, worn = rules.backgrounds(self._player.account_id)
            self._player.push("gs2c_main_scene_fashion_list",
                              {"wear_fashion": worn, "fashion_list": owned, "clicked_red_fashion_list": owned})
            self._player.log(f"[gate] pushed gs2c_main_scene_fashion_list (worn={worn}, {len(owned)} owned)")
        except Exception as error:
            self._player.log(f"[gate] push main_scene_fashion_list failed: {error}")

    # Sends the hub screen character. An error is only logged.
    def push_hub_character(self) -> None:
        try:
            placed = rules.hub_character(self._player.account_id)
            self._player.push("gs2c_buddy_spine_info", {"buddy_spine_info": placed})
            self._player.log(f"[gate] pushed gs2c_buddy_spine_info (buddy_id={placed.get('buddy_id')})")
        except Exception as error:
            self._player.log(f"[gate] push buddy_spine_info failed: {error}")

    # Sends the owned pictures and where they hang. An error is only logged.
    def push_pictures(self) -> None:
        try:
            owned = self.owned_pictures()
            frames = state_store.get_chartlet_frames(self._player.account_id)
            self._player.push("gs2c_chartlet_list", {"chartlets": owned, "chartlet_frames": frames})
            self._player.log(f"[gate] pushed gs2c_chartlet_list ({len(owned)} owned photo(s), "
                             f"{len(frames)} frame placement(s))")
        except Exception as error:
            self._player.log(f"[gate] push chartlet_list failed: {error}")

    # Messages. Failures are logged; the screens still get their answer.

    # Saves the hub screen character.
    def _on_hub_character(self, request: Request) -> None:
        try:
            stored = rules.save_hub_character(self._player.account_id, request.body.get("buddy_spine_info") or {})
            self._player.log(f"[gate] saved buddy_spine {stored} for {self._player.account_id}")
        except Exception as error:
            self._player.log(f"[gate] buddy_spine save failed: {error}")
        self._player.reply(request, {"errcode": OK})

    # Wears an owned character outfit, then sends that character's outfits.
    def _on_outfit(self, request: Request) -> None:
        character, outfit = request.body.get("buddy_id"), request.body.get("id")
        error_number = OK
        try:
            row = self._catalog.get(character)
            if not row or outfit not in outfits.owned_by_account(self._player.account_id, row):
                error_number = REFUSED
                self._player.log(f"[gate] {request.name}: buddy={character} fashion={outfit} not a valid owned skin -- rejecting")
            else:
                state_store.set_worn_fashion(self._player.account_id, character, outfit)
                self._player.log(f"[gate] {request.name}: buddy={character} -> fashion {outfit} (persisted)")
        except Exception as error:
            error_number = REFUSED
            self._player.log(f"[gate] c2gs_change_buddy_fashion failed: {error}")
        self._player.reply(request, {"errcode": error_number})
        if error_number == OK:
            try:
                self.push_character_outfit(character)
            except Exception as error:
                self._player.log(f"[gate] push gs2c_buddy_fashion_info failed: {error}")

    # Wears or takes off a weapon outfit.
    def _on_weapon_skin(self, request: Request) -> None:
        skin, wear = request.body.get("id"), bool(request.body.get("is_wear"))
        error_number = OK
        try:
            if rules.wear_weapon_skin(self._player.account_id, skin, wear):
                self._player.log(f"[gate] {request.name}: fashion={skin} is_wear={wear} (persisted)")
            else:
                error_number = REFUSED
                self._player.log(f"[gate] {request.name}: unknown fashion {skin} -- rejecting")
        except Exception as error:
            error_number = REFUSED
            self._player.log(f"[gate] c2gs_change_equip_fashion failed: {error}")
        self._player.reply(request, {"errcode": error_number})
        if error_number == OK and skin:
            try:
                self._player.push("gs2c_equip_fashion_update", {"equip_fashion": {"id": skin, "is_wear": wear}})
            except Exception as error:
                self._player.log(f"[gate] push gs2c_equip_fashion_update failed: {error}")

    # Saves the hub background if the account owns it (it is bought in the exchange shop).
    # An unowned one is not saved: it used to be, and showed as none at the next login.
    # The game is sent the real list again so that its screen agrees.
    def _on_background(self, request: Request) -> None:
        try:
            background = request.body.get("fashion_id")
            if background and background in rules.backgrounds(self._player.account_id)[0]:
                state_store.set_worn_scene_fashion(self._player.account_id, background)
                self._player.log(f"[gate] {request.name}: -> {background}")
            elif background:
                self._player.log(f"[gate] {request.name}: REFUSED, background {background} is not owned")
                self.push_backgrounds()
        except Exception as error:
            self._player.log(f"[gate] c2gs_main_scene_wear_fashion failed: {error}")
        self._player.reply(request, {"errcode": OK})

    # Saves where the pictures hang, leaving out pictures the account does not own, and echoes it back before answering.
    def _on_pictures(self, request: Request) -> None:
        try:
            sent = request.body.get("chartlet_frames") or []
            frames = rules.owned_placements(self._player.account_id, sent)
            state_store.set_chartlet_frames(self._player.account_id, frames)
            self._player.log(f"[gate] {request.name}: saved {len(frames)} frame placement(s), "
                             f"{len(sent) - len(frames)} left out as not owned")
            self._player.push("gs2c_chartlet_frame_update", {"chartlet_frames": frames})
        except Exception as error:
            self._player.log(f"[gate] c2gs_chartlet_up failed: {error}")
        self._player.reply(request, {"errcode": OK})
