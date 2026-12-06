# The Archive menu on the game server: saves what the player looked at or unlocked, and sends the Archive's lists.

from typing import Callable

from features.archive import compendium
import state_store
from core.confirm import OK, confirming
from core.connection import Connection
from core.router import Request, Router
from features.archive import rules

# How many of a collectible a reward message shows: collectibles are owned once.
ONE = 1
# "No bag entry" in a reward message: collectibles are not bag items.
NO_BAG_ID = 0
# "Not from a game system" in a reward message: the game then shows a plain reward.
NO_SOURCE = 0


# One player's Archive.
class Archive:
    # `player` is the connection, and `buddy_ids` the characters that have news pages.
    # `fight_session` gives the player's battle, if any: it must hear of tutorials finished during a battle.
    def __init__(self, player: Connection, buddy_ids: list[int], fight_session: Callable[[], object]) -> None:
        self._player = player                  # the connection this Archive belongs to
        self._buddy_ids = buddy_ids            # one character news page each
        self._fight_session = fight_session    # the running battle, or None

    # Tells `router` which messages are the Archive's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_click_action", confirming(self._player, self._save_read_mark))
        router.add("c2gs_batch_click_action", confirming(self._player, self._save_read_marks))
        router.add("c2gs_complete_guide", confirming(self._player, self._save_guide))
        router.add("c2gs_complete_teaching", confirming(self._player, self._save_teaching))
        router.add("c2gs_read_buddy_voice", confirming(self._player, self._save_voice_read))
        router.add("c2gs_buddy_archives_change", confirming(self._player, self._save_profile_read))
        router.add("c2gs_world_dictionary_finish", confirming(self._player, self._unlock_word))
        router.add("c2gs_click_collection_id", self._on_collectible_seen)
        router.add("c2gs_sign_out_collection_ui", self._on_all_collectibles_seen)

    # Client messages

    # Marks one entry read. `body` gives its kind and id; unknown kinds are ignored.
    def _save_read_mark(self, body: dict) -> None:
        mark = rules.MARK_READ.get(body.get("arch_type"))
        if mark is not None and body.get("id") is not None:
            mark(self._player.account_id, body["id"])
            self._player.log(f"[gate] archive kind {body['arch_type']} id={body['id']} marked read")

    # Marks the listed entries read, for the kinds the server saves in batches.
    def _save_read_marks(self, body: dict) -> None:
        kind = body.get("arch_type")
        if kind not in rules.MARKED_IN_BATCHES:
            return
        entry_ids = body.get("id_list") or []
        for entry_id in entry_ids:
            rules.MARK_READ[kind](self._player.account_id, entry_id)
        self._player.log(f"[gate] archive kind {kind} ids={entry_ids} marked read")

    # Counts a finished tutorial guide and tells a running battle, which may be waiting for it.
    # A failure in the battle is logged separately, so it is not mistaken for a failed save.
    def _save_guide(self, body: dict) -> None:
        guide_id = body.get("id")
        count = state_store.bump_guide_completed(self._player.account_id, guide_id)
        self._player.log(f"[gate] c2gs_complete_guide id={guide_id} (counter now {count})")
        battle = self._fight_session()
        if battle is not None and guide_id is not None:
            try:
                battle.gate_calls.on_guide_completed(guide_id)
            except Exception as error:
                self._player.log(f"[gate] on_guide_completed hand-off failed: {error}")

    # Saves a finished teaching lesson group (`body` holds its id).
    def _save_teaching(self, body: dict) -> None:
        state_store.mark_teaching_finished(self._player.account_id, body.get("id"))
        self._player.log(f"[gate] teaching {body.get('id')} finished")

    # Saves that a voice line was listened to.
    def _save_voice_read(self, body: dict) -> None:
        if body.get("voice_id") is not None:
            state_store.mark_buddy_voice_read(self._player.account_id, body["voice_id"])
            self._player.log(f"[gate] voice line {body['voice_id']} read")

    # Saves that a character's profile page was read.
    def _save_profile_read(self, body: dict) -> None:
        if body.get("archive_id") is not None:
            state_store.mark_buddy_archive_read(self._player.account_id, body["archive_id"])
            self._player.log(f"[gate] character {body.get('id')} profile page {body['archive_id']} read")

    # Unlocks the glossary entry a story mentioned and sends the updated entry.
    def _unlock_word(self, body: dict) -> None:
        if body.get("id") is None:
            return
        state_store.mark_world_dic_unlocked(self._player.account_id, body["id"])
        self._player.log(f"[gate] glossary entry {body['id']} unlocked by a story")
        self.push_glossary_entry(body["id"])

    # Removes one collectible's "new" dot. A failure here is not caught, unlike the other marks.
    def _on_collectible_seen(self, request: Request) -> None:
        collectible = request.body.get("collection_id")
        if collectible is not None:
            state_store.compendium_clear_red(self._player.account_id, int(collectible))
        self._player.reply(request, {"errcode": OK})

    # Removes every collectible's "new" dot, when the player leaves the collection screen.
    def _on_all_collectibles_seen(self, request: Request) -> None:
        state_store.compendium_clear_red(self._player.account_id, None)
        self._player.reply(request, {"errcode": OK})

    # Rewards from play

    # Gives a collectible found in a stage and tells the game. Returns whether it is new to the player.
    def grant_collection(self, collection_id: int) -> bool:
        added = state_store.compendium_add(self._player.account_id, collection_id)
        if added:
            self._player.push("gs2c_chapter_collection_data", {"collection_data": {"id": collection_id, "red_status": True}})
        award = {"id": collection_id, "count": ONE, "uuid": NO_BAG_ID}
        self._player.push("gs2c_award_record", {"award_list": [award], "source_system_id": NO_SOURCE})
        self._player.log(f"[gate] compendium entry {collection_id} granted ({'new' if added else 'already owned'})")
        return added

    # Shows the page of an enemy met for the first time, as new. An error is only logged.
    def push_enemy_encountered(self, enemy_id: int) -> None:
        self._push_safely("gs2c_enemy_information_data",
                          lambda: {"enemy_information_data": rules.enemy_entry(enemy_id, locked=False, new=True)})

    # Lists sent at login and after changes

    # Sends `message` with the body `build` makes. An error in either is only logged, so one broken page cannot stop login.
    def _push_safely(self, message: str, build: Callable[[], dict]) -> None:
        try:
            self._player.push(message, build())
            self._player.log(f"[gate] pushed {message}")
        except Exception as error:
            self._player.log(f"[gate] push {message} failed: {error}")

    # The account's saved ids from `getter`, as a set.
    def _ids(self, getter) -> set:
        return set(getter(self._player.account_id))

    # Sends the collectibles the player owns.
    def push_collections(self) -> None:
        self._push_safely("gs2c_chapter_collection_list",
                          lambda: {"collection_list": compendium.list_payload(self._player.account_id)})

    # Sends the whole glossary.
    def push_glossary(self) -> None:
        self._push_safely("gs2c_world_dictionary_list", lambda: {"world_dictionary_list": rules.glossary_list(
            self._ids(state_store.get_finished_node_ids), self._ids(state_store.get_world_dic_unlocked_ids),
            self._ids(state_store.get_world_dic_read_ids))})

    # Sends one glossary entry again after it changed.
    def push_glossary_entry(self, entry_id: int) -> None:
        self._push_safely("gs2c_world_dictionary_data", lambda: {"world_dictionary_data": rules.glossary_entry(
            entry_id, self._ids(state_store.get_finished_node_ids), self._ids(state_store.get_world_dic_unlocked_ids),
            self._ids(state_store.get_world_dic_read_ids))})

    # Sends the photo album.
    def push_album(self) -> None:
        self._push_safely("gs2c_album_list", lambda: {"album_list": rules.stage_gated_list(
            rules.ALBUM_NODE_GATE, self._ids(state_store.get_finished_node_ids), self._ids(state_store.get_album_read_ids))})

    # Sends the weapon pages for the weapons the player owns.
    def push_weapon_pages(self) -> None:
        self._push_safely("gs2c_equip_arch_list", lambda: {"equip_arch_list": rules.weapon_list(
            [weapon["weapon_id"] for weapon in state_store.list_instances(self._player.account_id).values()],
            self._ids(state_store.get_equip_archive_read_ids))})

    # Sends the ancient mark pages for every mark the player has ever had, so the game shows those as obtained.
    def push_puzzle_pages(self) -> None:
        self._push_safely("gs2c_puzzle_arch_list", lambda: {"puzzle_arch_list": rules.puzzle_list(
            state_store.get_puzzle_archive_ids(self._player.account_id), self._ids(state_store.get_puzzle_read_ids))})

    # Sends the enemy pages.
    def push_enemy_pages(self) -> None:
        self._push_safely("gs2c_enemy_information_list", lambda: {"enemy_information_list": rules.enemy_list(
            self._ids(state_store.get_encountered_enemy_ids), self._ids(state_store.get_enemy_intel_read_ids))})

    # Sends the story recaps.
    def push_story_recaps(self) -> None:
        self._push_safely("gs2c_move_video_list", lambda: {"move_video_list": rules.stage_gated_list(
            rules.STORY_RECAP_NODE_GATE, self._ids(state_store.get_finished_node_ids),
            self._ids(state_store.get_story_recap_read_ids))})

    # Sends the character news pages.
    def push_character_news(self) -> None:
        self._push_safely("gs2c_concern_net_list", lambda: {"concern_buddy_list": rules.news_list(
            self._buddy_ids, self._ids(state_store.get_concern_net_read_ids))})

    # Sends the voice lines the player may hear; sent again when affection rises.
    def push_voices(self) -> None:
        self._push_safely("gs2c_all_buddy_voice_info", lambda: {"voice_info": rules.voice_list(
            self._ids(state_store.get_buddy_voice_read_ids),
            lambda buddy_id: state_store.get_buddy_favor(self._player.account_id, buddy_id)["favor_lv"])})

    # Sends the finished tutorial guides and lessons, so the game does not show them again.
    def push_guides(self) -> None:
        self._push_safely("gs2c_guide", lambda: {
            "guide_list": state_store.get_finished_guide_ids(self._player.account_id),
            "teaching_list": state_store.get_finished_teaching_ids(self._player.account_id)})
