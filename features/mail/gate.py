# The mailbox on the gate server: answers the mail messages and sends the player new mail.

from typing import Callable, Optional

import clock
from core.connection import Connection
from core.router import Request, Router
from features.mail import rules

# "Bag full": BAG_NOT_ENOUGHT in the game's error table (err_code), which shows "Insufficient backpack space".
# The server used 2 before, which the table does not have, so the game showed nothing.
BAG_FULL_ERROR = 1071
# Game version -> mail language. Only English and Chinese mail texts exist here; only CN Android reads Chinese.
LANGUAGE_BY_CHANNEL = {"cn": "CN"}


# One player's mail on the game server. There is one per connection because it acts for that connection's player.
class Mailbox:
    # `player` is the connection; the other two give items and check bag space.
    # They are passed in because items and bags are not part of mail.
    def __init__(self, player: Connection, grant_items: Callable, split_bag_overflow: Callable) -> None:
        self._player = player                              # the connection this mailbox belongs to
        self._grant_items = grant_items                    # gives items to the player (claimed mail attachments)
        self._split_bag_overflow = split_bag_overflow      # items -> (those that fit in the bag, those that do not)

    # Tells `router` which messages are mail's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_mail_read", self._on_read)
        router.add("c2gs_mail_important", self._on_toggle_important)
        router.add("c2gs_mail_delete_read", self._on_delete_read)
        router.add("c2gs_mail_get_all", self._on_claim_all)

    # The mail language for this player's game. Worked out on each use because the game version is only known after login.
    @property
    def language(self) -> str:
        return LANGUAGE_BY_CHANNEL.get(self._player.client_channel, rules.DEFAULT_LANGUAGE)

    # Sending mail

    # Sends the game the whole mailbox, during login. An error is only logged, so a mail problem cannot stop the rest of login.
    def push_list(self) -> None:
        if not self._player.account_id:
            return
        try:
            payload = rules.list_payload(self._player.account_id, int(clock.time()), self.language)
            self._player.push("gs2c_mail_list", payload)
            self._player.log(f"[gate] pushed gs2c_mail_list ({len(payload['mail_list'])} mails)")
        except Exception as error:
            self._player.log(f"[gate] push mail_list failed: {error}")

    # Shows the game the new `mail`. Errors are not caught here: each caller decides what a failure may interrupt.
    def announce(self, mail: rules.Mail) -> None:
        self._player.push("gs2c_mail_update", {"mail": rules.render(mail, self.language)})

    # Creates the birthday mail if due and returns it, else None.
    # Does not show it: at login it is in the full list, otherwise the caller announces it.
    # Errors are only logged, to protect login.
    def send_birthday_if_due(self) -> Optional[rules.Mail]:
        if not self._player.account_id:
            return None
        try:
            now = int(clock.time())
            mail = rules.send_birthday_if_due(self._player.account_id, now, clock.localtime(now))
            if mail is not None:
                self._player.log(f"[gate] birthday mail {mail['uuid']} sent to {self._player.account_id}")
            return mail
        except Exception as error:
            self._player.log(f"[gate] birthday mail failed: {error}")
            return None

    # Mails the player the `items` that did not fit in the bag and shows the mail.
    # Errors are only logged, so the rest of the reward is still given.
    def send_overflow(self, items: rules.Items) -> None:
        try:
            mail = rules.send_template(self._player.account_id, rules.WAREHOUSE_FULL_TEMPLATE, int(clock.time()), attachments=items)
            if mail is None:
                return
            self.announce(mail)
            self._player.log(f"[gate] bag full: {items} sent by mail {mail['uuid']}")
        except Exception as error:
            self._player.log(f"[gate] overflow mail failed: {error}")

    # Client messages

    # Claims or opens one mail (`request` holds its number).
    # Bag space is checked first, so a mail is never marked read if its items do not fit.
    def _on_read(self, request: Request) -> None:
        now = int(clock.time())
        uuid = int(request.body.get("uuid") or rules.NO_MAIL_ID)
        if self._fits_in_bag(uuid, now):
            error, items = rules.read(self._player.account_id, uuid, now)
        else:
            error, items = BAG_FULL_ERROR, []                  # the mail stays unread
        self._answer(request, {"errcode": error, "uuid": uuid, "read": error == rules.OK}, items)

    # Stars or unstars one mail, and answers with the new state for the game to show.
    def _on_toggle_important(self, request: Request) -> None:
        uuid = int(request.body.get("uuid") or rules.NO_MAIL_ID)
        error, important = rules.toggle_important(self._player.account_id, uuid, int(clock.time()))
        self._answer(request, {"errcode": error, "uuid": uuid, "important": important})

    # The "delete read" button. Answers with the removed mails' numbers, which the game takes off its list.
    def _on_delete_read(self, request: Request) -> None:
        deleted = rules.delete_read(self._player.account_id, int(clock.time()))
        self._answer(request, {"uuid_list": deleted})

    # The "claim all" button; answers with the claimed numbers.
    # Each mail is checked against the bag on its own, so together they can overfill it: grant_items then mails the excess back.
    def _on_claim_all(self, request: Request) -> None:
        now = int(clock.time())
        wanted = [int(uuid) for uuid in request.body.get("uuid_list") or []]
        fitting = [uuid for uuid in wanted if self._fits_in_bag(uuid, now)]
        claimed, items = rules.claim_all(self._player.account_id, fitting, now)
        self._answer(request, {"errcode": rules.OK, "mail_got_list": claimed}, items)

    # Whether all of the mail's items fit in the bag now: a mail is claimed whole or not at all.
    def _fits_in_bag(self, uuid: int, now: int) -> bool:
        _fitting, overflow = self._split_bag_overflow(rules.pending_attachments(self._player.account_id, uuid, now))
        return not overflow

    # Ends every mail request: answers with `response`, then gives `items`, then logs.
    # Shared so that all four keep this order of sends.
    def _answer(self, request: Request, response: dict, items: rules.Items = ()) -> None:
        self._player.reply(request, response)
        if items:
            self._grant_items(items)
        self._player.log(f"[gate] {request.name} -> {response} grant={list(items)}")

    # Shows the birthday notice. An error is only logged.
    def push_birthday_notice(self) -> None:
        try:
            self._player.push("gs2c_brith_day_notice", {})    # the game spells it "brith"
            self._player.log("[gate] pushed gs2c_brith_day_notice")
        except Exception as error:
            self._player.log(f"[gate] push brith_day_notice failed: {error}")

    # While connected: sends today's birthday mail if it is due, with the notice.
    def announce_birthday_today(self) -> None:
        sent = self.send_birthday_if_due()
        if sent is None:
            return
        try:
            self.announce(sent)
        except Exception as error:
            self._player.log(f"[gate] push mail_update failed: {error}")
        self.push_birthday_notice()
