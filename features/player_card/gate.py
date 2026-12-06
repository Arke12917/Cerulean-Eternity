# The player card on the game server: saves the player's choices and sends the card's contents at login.

from typing import Callable, Optional

import account_store
import state_store
from core import results
from core.confirm import confirming
from core.connection import Connection
from core.router import Request, Router
from features.player_card import rules


# One player's card.
class PlayerCard:
    # `player` is the connection. `update_achievements` re-checks the achievements given to it.
    # `after_birthday` sends a birthday mail if the new birthday is today; `owns_avatar` says whether an avatar is unlocked.
    # All three are passed in: they belong to other features.
    def __init__(self, player: Connection, update_achievements: Callable[[set], None], after_birthday: Callable[[], None],
                 owns_avatar: Callable[[int], bool]) -> None:
        self._player = player                              # the connection this card belongs to
        self._update_achievements = update_achievements    # one achievement depends on the support slots
        self._after_birthday = after_birthday              # a birthday set to today brings today's birthday mail
        self._owns_avatar = owns_avatar                    # the avatar list is the inventory's

    # Tells `router` which messages are the player card's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_set_face_id", confirming(self._player, self._save_face))
        router.add("c2gs_appoint_show_buddy", confirming(self._player, self._save_shown_characters))
        router.add("c2gs_set_assist_buddy", confirming(self._player, self._save_assist))
        router.add("c2gs_business_card_wear", confirming(self._player, self._save_business_card))
        router.add("c2gs_title_wear", confirming(self._player, self._save_title))
        router.add("c2gs_title_take_off", confirming(self._player, self._remove_title))
        router.add("c2gs_set_quotation", confirming(self._player, self._save_quotation))
        router.add("c2gs_set_board_id", confirming(self._player, self._save_board))
        router.add("c2gs_title_list", self._on_title_list)
        router.add("c2gs_set_birthday", self._on_set_birthday)
        router.add("c2gs_rename", self._on_rename)
        router.add("c2gs_play_story_rename", self._on_story_rename)

    # Sent at login

    # Sends the player's own details (birthday, signature, avatar, main-screen character). An error is only logged.
    def push_player_info(self) -> None:
        try:
            self._player.push("gs2c_player_info", rules.player_info(state_store.load_profile(self._player.account_id)))
            self._player.log("[gate] pushed gs2c_player_info")
        except Exception as error:
            self._player.log(f"[gate] push player_info failed: {error}")

    # Sends the characters shown on the card and the support slots. An error is only logged.
    def push_shown_characters(self) -> None:
        try:
            profile = state_store.load_profile(self._player.account_id)
            self._player.push("gs2c_buddy_show_info", rules.shown_characters(profile))
            self._player.log("[gate] pushed gs2c_buddy_show_info")
        except Exception as error:
            self._player.log(f"[gate] push buddy_show_info failed: {error}")

    # Sends the owned business cards, at login and after a new one is earned. An error is only logged.
    def push_business_cards(self) -> None:
        try:
            profile = state_store.load_profile(self._player.account_id)
            body = rules.business_cards(rules.owned_cards(self._player.account_id), profile)
            self._player.push("gs2c_business_cards", body)
            self._player.log(f"[gate] pushed gs2c_business_cards ({len(body['business_cards'])} cards, using {body['using']})")
        except Exception as error:
            self._player.log(f"[gate] push business_cards failed: {error}")

    # Client messages

    # Saves `fields` on the account and logs them.
    def _save(self, **fields) -> None:
        state_store.update_profile(self._player.account_id, **fields)
        self._player.log(f"[gate] saved {fields} for {self._player.account_id}")

    # Saves the chosen avatar from `body`, if it names one the player has unlocked.
    def _save_face(self, body: dict) -> None:
        face = body.get("face_id")
        if face is None:
            return
        if not self._owns_avatar(face):
            self._player.log(f"[gate] set_face_id refused: avatar {face} is not unlocked")
            return
        self._save(face_id=face)

    # Saves the characters chosen to be shown; a message without a list means an empty one.
    def _save_shown_characters(self, body: dict) -> None:
        self._save(appoint_buddy_list=list(body.get("buddy_id_list") or []))

    # Puts a character in a support slot (no character empties it), then re-checks the achievement about support slots.
    # A slot number below 1 is ignored.
    def _save_assist(self, body: dict) -> None:
        slot = body.get("index")
        if slot is None or slot < rules.FIRST_ASSIST_SLOT:
            return
        profile = state_store.load_profile(self._player.account_id)
        slots = rules.with_assist(profile.get("assist_buddy_list") or [], slot, body.get("buddy_id") or rules.EMPTY_SLOT)
        self._save(assist_buddy_list=slots)
        self._update_achievements({rules.ASSIST_ACHIEVEMENT})

    # Saves the chosen business card if the player owns it.
    def _save_business_card(self, body: dict) -> None:
        card = body.get("business_card")
        if card is None:
            return
        if card not in rules.owned_cards(self._player.account_id):
            self._player.log(f"[gate] business_card_wear refused: {card} not owned")
            return
        self._save(using_card=card)

    # Saves the chosen title if the player owns it.
    def _save_title(self, body: dict) -> None:
        title = body.get("title_id")
        if title is None:
            return
        if title not in rules.owned_titles(self._player.account_id):
            self._player.log(f"[gate] title_wear refused: {title} not owned")
            return
        self._save(worn_title=title)

    # Takes the worn title off. `body` is unused: every save function takes the message's fields.
    def _remove_title(self, body: dict) -> None:
        self._save(worn_title=rules.NO_TITLE)

    # Saves the signature line, which may be empty.
    def _save_quotation(self, body: dict) -> None:
        if body.get("quotation") is not None:
            self._save(quotation=body["quotation"])

    # Saves the main-screen character. 0 is ignored, because the game cannot show "no character".
    def _save_board(self, body: dict) -> None:
        if body.get("id"):
            self._save(board_id=body["id"])

    # Answers with the owned titles. If building the list fails, the request gets no answer.
    def _on_title_list(self, request: Request) -> None:
        try:
            profile = state_store.load_profile(self._player.account_id)
            body, worn = rules.title_list(rules.owned_titles(self._player.account_id), profile)
            self._player.reply(request, body)
            self._player.log(f"[gate] answered c2gs_title_list ({len(body['titles'])} titles, worn {worn})")
        except Exception as error:
            self._player.log(f"[gate] title_list failed: {error}")

    # Saves the birthday if it is a real date. The answer goes first, so a birthday mail for today arrives after it.
    def _on_set_birthday(self, request: Request) -> None:
        month = int(request.body.get("birth_month") or rules.NOT_SET)
        day = int(request.body.get("birth_day") or rules.NOT_SET)
        error = rules.INVALID_BIRTHDAY
        if rules.is_valid_birthday(month, day):
            state_store.update_profile(self._player.account_id, birth_month=month, birth_day=day)
            error = rules.OK
        self._player.reply(request, {"errcode": error})
        self._player.log(f"[gate] c2gs_set_birthday {month}/{day} -> err={error}")
        if error == rules.OK:
            self._after_birthday()

    # Saves a new name and writes it to disk at once. Returns the answer code and the tidied name.
    # `counted` adds to the number of renames the game is told, which renaming during the story does not.
    def _set_name(self, text: Optional[str], counted: bool) -> tuple[int, str]:
        name = rules.tidy_name(text)
        if not rules.is_valid_name(name):
            return results.REFUSED, name
        fields = {"nickname": name}
        if counted:
            profile = state_store.load_profile(self._player.account_id)
            fields["rename_cnt"] = int(profile.get("rename_cnt") or 0) + 1
        state_store.update_profile(self._player.account_id, **fields)
        account_store.get_store().flush_now(self._player.account_id)
        return results.OK, name

    # Answers a rename from the profile screen.
    def _on_rename(self, request: Request) -> None:
        error, _name = self._set_name(request.body.get("new_name"), counted=True)
        self._player.reply(request, {"errcode": error})
        self._player.log(f"[gate] c2gs_rename {request.body.get('new_name')!r} -> err={error}")

    # Answers the rename the story asks for, which also gets the saved name back.
    def _on_story_rename(self, request: Request) -> None:
        error, name = self._set_name(request.body.get("new_name"), counted=False)
        self._player.reply(request, {"errcode": error, "new_name": name})
        self._player.log(f"[gate] c2gs_play_story_rename {request.body.get('new_name')!r} -> err={error}")
