# Which outfits and pictures an account has and wears, and saving the hub screen's character.

from features.wardrobe import outfits
import state_store
from features.wardrobe import data


# The outfit worn on a character, or 0 for a character not in the character table `catalog`.
def worn_outfit(account_id: str, catalog: dict, character: int) -> int:
    row = catalog.get(character)
    return outfits.worn_by_account(account_id, row) if row else 0


# A character's outfits as the game receives them, or None when there is nothing to send.
# An unowned character lists only outfits bought for it, without its default one.
def outfit_entry(account_id: str, catalog: dict, character: int) -> dict:
    row = catalog.get(character)
    if not row:
        return None
    listed = outfits.owned_by_account(account_id, row)
    owned = state_store.is_buddy_owned(account_id, character)
    if not owned:
        listed = [outfit for outfit in listed if outfit != row["fashion_id"]]
        if not listed:
            return None
    entry = {"id": row["id"], "fashions": [{"id": outfit, "is_read": True} for outfit in listed]}
    worn = worn_outfit(account_id, catalog, character)
    if owned or worn in listed:
        entry["wearing_id"] = worn
    return entry


# The weapon outfit a character's weapon shows: its listed outfit if worn and owned, else 0.
def worn_weapon_skin(account_id: str, character: int) -> int:
    skin = data.SKIN_BY_CHARACTER.get(character)
    if not skin:
        return 0
    worn = state_store.get_worn_weapon_fashions(account_id).get(skin["sub_type"])
    if worn != skin["id"]:
        return 0
    return worn if outfits.owns_weapon_skin(state_store.load_profile(account_id), worn) else 0


# The owned weapon outfits as the game receives them.
def weapon_skin_entries(account_id: str) -> list:
    worn = state_store.get_worn_weapon_fashions(account_id)
    profile = state_store.load_profile(account_id)
    return [{"id": skin_id, "is_wear": worn.get(row["sub_type"]) == skin_id}
            for skin_id, row in data.WEAPON_SKINS.items()
            if not row["is_hide"] and outfits.owns_weapon_skin(profile, skin_id)]


# Wears or takes off a weapon outfit. Taking off needs no ownership. Returns False when refused.
def wear_weapon_skin(account_id: str, skin_id, wear: bool) -> bool:
    row = data.WEAPON_SKINS.get(skin_id)
    if not row or (wear and not outfits.owns_weapon_skin(state_store.load_profile(account_id), skin_id)):
        return False
    state_store.set_worn_weapon_fashion(account_id, row["sub_type"], skin_id if wear else 0)
    return True


# Whether every listed item is an outfit the account already has, of any kind.
def all_owned(account_id: str, roster: list, item_list: list) -> bool:
    if not item_list or not all(outfits.is_outfit(item) for item in item_list):
        return False
    profile = state_store.load_profile(account_id)
    owned = set(profile.get("owned_fashion_ids") or [])
    for row in roster:
        owned.update(outfits.buddy_outfits(profile, row))
    owned.update(skin for skin in data.WEAPON_SKINS if outfits.owns_weapon_skin(profile, skin))
    return all(item in owned for item in item_list)


# (owned hub backgrounds, the one worn or 0).
def backgrounds(account_id: str) -> tuple[list, int]:
    owned_outfits = state_store.get_owned_fashion_ids(account_id)
    owned = [background for background in data.HUB_BACKGROUNDS if background in owned_outfits]
    worn = state_store.get_worn_scene_fashion(account_id)
    return owned, worn if worn in owned else 0


# The account's picture frame pictures: from finished story stages, then any given by rewards.
def owned_pictures(account_id: str) -> list:
    finished = set(state_store.get_finished_node_ids(account_id))
    owned = [picture for picture, stage in data.PICTURE_STAGES.items() if stage in finished]
    owned += [picture for picture in state_store.get_extra_chartlets(account_id) if picture not in owned]
    return owned


# The placements among `frames` ({"frame_id", "id" (the picture), ...}) whose picture the account owns.
# A placement of a picture that is not owned is left out; the game's own screen only offers owned ones.
def owned_placements(account_id: str, frames: list) -> list:
    owned = set(owned_pictures(account_id))
    return [frame for frame in frames if frame.get("id") in owned]


# The hub screen character as the game receives it.
def hub_character(account_id: str) -> dict:
    placed = dict(data.DEFAULT_HUB_CHARACTER)
    saved = state_store.load_profile(account_id).get("buddy_spine")
    if saved:
        placed.update(saved)
    return placed


# Saves the hub screen character: sent placement fields replace saved ones, and a pinned record sent as 0 is removed.
def save_hub_character(account_id: str, sent: dict) -> dict:
    stored = dict(state_store.load_profile(account_id).get("buddy_spine") or {})
    for field in data.PLACEMENT_FIELDS:
        if sent.get(field) is not None:
            stored[field] = sent[field]
    for field in data.PINNED_FIELDS:
        if field in sent:
            if int(sent.get(field) or 0) > 0:
                stored[field] = int(sent[field])
            else:
                stored.pop(field, None)
    state_store.update_profile(account_id, buddy_spine=stored)
    return stored
