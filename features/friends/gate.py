# Friends on the game server: answers the friend screen's messages and tells other online players about changes.

from typing import Callable, NamedTuple, Optional

import state_store
from core import awards, directory
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.friends import cards, chat, gifts, lists, relations
from features.achievements import rules as achievements

# The achievement condition type "send gifts to friends", re-checked after a gift.
GIFT_ACHIEVEMENT = 1149
# The "refused" answer to a message sent only as a yes or no.
REFUSED = relations.REFUSED


# What Friends uses of other features.
class FriendsServices(NamedTuple):
    character_catalog: dict               # character id -> its row in the game's character table, for worn outfits
    build_character: Callable             # (account, character): the full data of any account's character
    grant_items: Callable                 # gives reward items and shows them
    push_achievement_progress: Callable   # (condition types): re-checks and sends those achievements


# One player's friend screen.
class Friends:
    # `player` is the connection; `services` is what this feature uses of others.
    def __init__(self, player: Connection, services: FriendsServices) -> None:
        self._player = player        # the connection this belongs to
        self._services = services    # characters, items and achievements

    # Tells `router` which messages are these, so that the list lives with the feature.
    def register(self, router: Router) -> None:
        self._install_resolvers()
        router.add("c2gs_get_friendlist", self._on_friend_list)
        router.add("c2gs_get_applylist", self._on_request_list)
        router.add("c2gs_search_role", self._on_search)
        router.add("c2gs_get_role_snapinfo", self._on_player_card)
        router.add("c2gs_get_friendinfo", self._on_friend_card)
        router.add("c2gs_get_role_buddy_info", self._on_character_sheet)
        router.add("c2gs_apply_newfriend", self._on_apply)
        router.add("c2gs_accept_newfriend", self._on_accept)
        router.add("c2gs_accept_all_newfriend", self._on_accept_all)
        router.add("c2gs_refuse_newfriend", self._on_refuse)
        router.add("c2gs_refuse_all_newfriend", self._on_refuse_all)
        router.add("c2gs_delete_friend", self._on_delete)
        router.add("c2gs_set_friend_note", self._on_note)
        router.add("c2gs_blacklist_role", self._on_block)
        router.add("c2gs_blacklist_remove_role", self._on_unblock)
        router.add("c2gs_flush_recommendlist", self._on_suggestions)
        router.add("c2gs_present_friend_reward", self._on_send_gift)
        router.add("c2gs_get_present_reward", self._on_claim_gift)
        router.add("c2gs_one_click_claim_all_reward", self._on_claim_all_gifts)
        router.add("c2gs_friend_chat_msg", self._on_chat)
        router.add("c2gs_private_chat_friend", self._on_private_chat)
        router.add("c2gs_get_friend_chat_record", self._on_chat_history)

    # Sends which friends' gifts can be claimed and what was sent today. Errors reach the caller.
    def push_gifts(self) -> None:
        claimable, sent, total = gifts.status(self._player.account_id)
        body = {"get_friend_reward_list": claimable,
                "send_friend_uuid_list": [{"target_uuid": uuid, "send_cnt": count} for uuid, count in sent.items()],
                "send_cnt": total}
        self._player.push("gs2c_friend_persent_data", body)

    # Lists and cards

    # The friend list and block list, followed by the gift state.
    def _on_friend_list(self, request: Request) -> None:
        friends, blocked = lists.friends_and_blocked(self._player.account_id)
        self._player.reply(request, {"friend_list": friends, "blacklist": blocked})
        self._player.log(f"[gate] answered {request.name} ({len(friends)} friends, {len(blocked)} blocked)")
        self._try_push_gifts()

    # The waiting friend requests.
    def _on_request_list(self, request: Request) -> None:
        waiting = lists.requests(self._player.account_id)
        self._player.reply(request, {"apply_list": waiting})
        self._player.log(f"[gate] answered {request.name} ({len(waiting)} pending)")

    # Search by player id or nickname.
    def _on_search(self, request: Request) -> None:
        uuid, name = request.body.get("target_uuid") or 0, request.body.get("target_name") or ""
        found = lists.search(self._player.account_id, uuid, name)
        self._player.reply(request, {"role_list": found})
        self._player.log(f"[gate] {request.name} uuid={uuid} name={name!r} -> {len(found)}")

    # Any player's card. An unknown id gets no answer.
    def _on_player_card(self, request: Request) -> None:
        card = lists.card_of(self._player.account_id, request.body.get("target_uuid"))
        if card is None:
            self._player.log(f"[gate] {request.name}: unknown uuid {request.body.get('target_uuid')}")
            return
        self._player.reply(request, {"role_info": card})

    # A friend's card. An unknown id gets no answer.
    def _on_friend_card(self, request: Request) -> None:
        me, target = self._player.account_id, self._target(request)
        profiles = {account: state_store.load_profile(account) for account in (me, target) if account}
        if not target:
            return
        self._player.reply(request, {"friend_info": cards.friend_card(profiles[me], target, profiles[target])})

    # A friend's character sheet.
    def _on_character_sheet(self, request: Request) -> None:
        target = self._target(request)
        character = int(request.body.get("buddy_id") or 0) if target else 0
        sheet = cards.character_sheet(target, character, self._services.build_character) if target else None
        if sheet is None:
            self._player.log(f"[gate] {request.name} {request.body.get('target_uuid')}/{character}: not available")
            self._player.reply(request, {"errcode": REFUSED})
        else:
            self._player.reply(request, {"errcode": OK, "buddy_info": sheet})

    # A new set of suggested players, sent after the answer.
    def _on_suggestions(self, request: Request) -> None:
        self._player.reply(request, {"errcode": OK})
        suggested = lists.suggestions(self._player.account_id)
        self._player.push("gs2c_recommendlist", {"count": len(suggested), "recommend_list": suggested})

    # Requests, notes and blocking

    # Asks to be friends. When they had asked first, they are told at once that both are friends.
    def _on_apply(self, request: Request) -> None:
        target = self._target(request)
        error_number, became = relations.apply(self._player.account_id, target)
        self._player.reply(request, {"errcode": error_number})
        self._player.log(f"[gate] {request.name} -> {target} err={error_number} mutual_friends={became}")
        if became and target:
            self._tell_status(target, relations.FRIEND)

    # Accepts a request. The other player is told "friends" even when the accept was refused.
    def _on_accept(self, request: Request) -> None:
        target = self._target(request)
        error_number = relations.accept(self._player.account_id, target)
        self._player.reply(request, {"errcode": error_number})
        if target:
            self._tell_status(target, relations.FRIEND)
        self._player.log(f"[gate] {request.name} {target} err={error_number}")

    # Accepts every request.
    def _on_accept_all(self, request: Request) -> None:
        applicants = relations.accept_all(self._player.account_id)
        self._player.reply(request, {"errcode": OK})
        self._tell_all(applicants, relations.FRIEND)
        self._player.log(f"[gate] {request.name} ({len(applicants)})")

    # Refuses a request.
    def _on_refuse(self, request: Request) -> None:
        account = relations.refuse(self._player.account_id, request.body.get("target_uuid"))
        self._player.reply(request, {"errcode": OK})
        if account:
            self._tell_status(account, relations.APPLY)

    # Refuses every request.
    def _on_refuse_all(self, request: Request) -> None:
        applicants = relations.refuse_all(self._player.account_id)
        self._player.reply(request, {"errcode": OK})
        self._tell_all(applicants, relations.APPLY)

    # Ends a friendship.
    def _on_delete(self, request: Request) -> None:
        target = self._target(request)
        self._player.reply(request, {"errcode": relations.delete(self._player.account_id, target)})
        if target:
            self._tell_status(target, relations.APPLY)

    # Saves a note about a friend.
    def _on_note(self, request: Request) -> None:
        error_number = relations.set_note(self._player.account_id, request.body.get("target_uuid"), request.body.get("note"))
        self._player.reply(request, {"errcode": error_number})

    # Blocks a player.
    def _on_block(self, request: Request) -> None:
        self._player.reply(request, {"errcode": relations.block(self._player.account_id, self._target(request))})

    # Unblocks a player.
    def _on_unblock(self, request: Request) -> None:
        self._player.reply(request, {"errcode": relations.unblock(self._player.account_id, request.body.get("target_uuid"))})

    # Gifts

    # Sends today's gift. The answer is "refused" when nothing was paid.
    def _on_send_gift(self, request: Request) -> None:
        uuid = request.body.get("target_uuid")
        points = self._gift(uuid, claim=False)
        self._finish_gift(request, {"errcode": OK if points else REFUSED}, points, f"gift to {uuid}")

    # Claims a friend's gift, which also sends one back if today's limits allow.
    def _on_claim_gift(self, request: Request) -> None:
        uuid = request.body.get("target_uuid")
        points = self._gift(uuid, claim=True)
        self._finish_gift(request, {"errcode": OK}, points, f"claim of {uuid}")

    # Claims every listed friend's gift, sending gifts back.
    def _on_claim_all_gifts(self, request: Request) -> None:
        points = sum(self._gift(int(uuid), claim=True) for uuid in request.body.get("uuid_list") or [])
        self._finish_gift(request, {"errcode": OK}, points, "claim all")

    # Sends (after claiming theirs, if `claim`) a gift to the player `uuid`. Returns the points this player earned.
    def _gift(self, uuid, claim: bool) -> int:
        me, points = self._player.account_id, 0
        if claim and gifts.claim(me, uuid)[1]:
            points += gifts.REWARD_COUNT
        target = directory.account_by_uuid(uuid) if uuid else None
        if target is not None:
            error_number, paid = gifts.send(me, target)
            if error_number == relations.OK:
                achievements.bump(me, "gift_sent")
                self._services.push_achievement_progress({GIFT_ACHIEVEMENT})
                self._tell(target, "gs2c_add_friend_persent", {"target_uuid": directory.uuid_of(me)})
                self._push_their_gifts(target)
            if paid:
                points += gifts.REWARD_COUNT
        return points

    # Gives the points, then sends the gift state and the answer.
    def _finish_gift(self, request: Request, reply: dict, points: int, what: str) -> None:
        if points:
            self._services.grant_items([(gifts.REWARD_ITEM, points)], source_system_id=awards.FROM_FRIENDS)
        self._try_push_gifts()
        self._player.reply(request, reply)
        self._player.log(f"[gate] friend {what} by {self._player.account_id}: +{points} Mutual Aid Points")

    # push_gifts(), only logging an error.
    def _try_push_gifts(self) -> None:
        try:
            self.push_gifts()
        except Exception as error:
            self._player.log(f"[gate] push friend presents failed: {error}")

    # Chat

    # A chat message in the form with a message record. Empty text and non-friends are refused.
    def _on_chat(self, request: Request) -> None:
        text = (request.body.get("chat_msg") or {}).get("msg") or ""
        target = self._target(request)
        record = chat.send(self._player.account_id, target, text) if text else None
        if record is None:
            self._player.reply(request, {"errcode": REFUSED, "msg_idx": 0, "fix_text": ""})
            return
        self._player.reply(request, {"errcode": OK, "msg_idx": record["idx"], "fix_text": text})
        self._deliver(target, text, record)

    # The older chat message form with plain text, which may even be empty.
    def _on_private_chat(self, request: Request) -> None:
        text = request.body.get("chat_msg") or ""
        target = self._target(request)
        record = chat.send(self._player.account_id, target, text)
        self._player.reply(request, {"errcode": OK if record else REFUSED})
        if record:
            self._deliver(target, text, record)

    # A page of the chat history with a player.
    def _on_chat_history(self, request: Request) -> None:
        me, uuid = self._player.account_id, request.body.get("target_uuid")
        newest, limit = request.body.get("start_idx"), request.body.get("limit_num")
        records = chat.history_page(me, uuid, newest, limit or chat.PAGE_LENGTH) if uuid else []
        self._player.reply(request, {"errcode": OK, "chat_record": records})
        self._player.log(f"[gate] answered {request.name} ({me} -> {uuid}: {len(records)} messages, start_idx={newest}, "
                         f"limit={limit}, client={self._player.client_channel})")

    # Sends a saved chat message to the friend, if online.
    def _deliver(self, target, text: str, record: dict) -> None:
        message = chat.message(directory.uuid_of(self._player.account_id), text, record["t"], record["idx"])
        self._tell(target, "gs2c_friend_chat_info", {"chat_info": message})

    # Helpers

    # Sets how cards find a worn outfit, `outfit(profile, character)`, and a power, `power(account, character)`.
    # Done when the feature is set up, not before each message.
    # The leaderboards showed power 0 until someone had opened the friend screen.
    # Any account's characters can be built, so the resolvers do not depend on who set them.
    def _install_resolvers(self) -> None:
        cards.use_resolvers(
            outfit=lambda profile, character: cards.worn_outfit(self._services.character_catalog, profile, character),
            power=lambda account, character: cards.power_of(account, character, self._services.build_character))

    # The account named by the message's player id, or None.
    def _target(self, request: Request) -> Optional[str]:
        uuid = request.body.get("target_uuid")
        return directory.account_by_uuid(uuid) if uuid else None

    # Sends a message to another player if online. A failure is only logged.
    def _tell(self, account_id: str, name: str, body: dict) -> None:
        peer = directory.online_gate(account_id)
        if peer is None:
            return
        try:
            peer.push(name, body)
        except Exception as error:
            self._player.log(f"[gate] friend push {name} to {account_id} failed: {error}")

    # Tells another player how they now stand to this one.
    def _tell_status(self, account_id: str, status: int) -> None:
        self._tell(account_id, "gs2c_update_recommend_player_status",
                   {"target_uuid": directory.uuid_of(self._player.account_id), "friend_status": status})

    # Tells each known player in `uuids` the new status.
    def _tell_all(self, uuids: list, status: int) -> None:
        for uuid in uuids:
            account = directory.account_by_uuid(uuid)
            if account:
                self._tell_status(account, status)

    # Sends another online player their updated gift state. A failure is only logged.
    def _push_their_gifts(self, account_id: str) -> None:
        peer = directory.online_gate(account_id)
        if peer is None:
            return
        try:
            peer.friends.push_gifts()
        except Exception as error:
            self._player.log(f"[gate] friend presents push to {account_id} failed: {error}")
