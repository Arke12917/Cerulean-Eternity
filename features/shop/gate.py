# The shop on the game server: answers purchases and claims, and sends the shop's screens.

from typing import Callable, NamedTuple, Optional

import clock
import state_store
from core import daily_reset, item_ids
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.mail import rules as mail_rules
from features.shop import rules

# "Refused". Not in the game's error table, so the game only sees a failure.
REFUSED = 1
# "No source" in reward messages: the game shows the usual reward window.
NO_SOURCE = 0
# "No bag entry" in reward messages.
NO_BAG_ID = 0


# What the shop uses of other features.
class ShopServices(NamedTuple):
    grant_items: Callable          # gives items: (items, source_system_id=..., popup=...); puzzle pieces are given apart
    grant_puzzles: Callable        # gives puzzle pieces by id, one id per piece
    push_resources: Callable       # shows the player's currency amounts again
    push_resource: Callable        # shows one currency's amount again (by item id)
    seer_level: Callable           # the player's Seer level, which some gifts require
    owns_all_outfits: Callable     # whether the given items are all outfits already owned, so buying them is pointless
    period_key: Callable           # (period number, time) -> the weekly or monthly window number


# One player's shop.
class Shop:
    # `player` is the connection; `services` is what the shop needs from inventory, level and outfits.
    def __init__(self, player: Connection, services: ShopServices) -> None:
        self._player = player        # the connection this shop belongs to
        self._services = services    # the parts of other features the shop uses

    # Tells `router` which messages are the shop's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_simulate_recharge", self._on_purchase)
        router.add("c2gs_get_first_recharge_award", self._on_claim_first_offer)
        router.add("c2gs_get_first_recharge_day_award", self._on_claim_first_offer_daily)
        router.add("c2gs_sign_monthly_card", self._on_claim_card_day)
        router.add("c2gs_gift_shop_buy", self._on_buy_gift)

    # Sent at login and after purchases

    # Sends the top-up, card and first-offer screens. `state` is the saved record, if the caller already has it.
    # `card_update` is a card to send again on its own, which the game needs after that card changes.
    # An error is only logged.
    def push_recharge_state(self, state: Optional[dict] = None, card_update: Optional[int] = None) -> None:
        try:
            state = state if state is not None else state_store.get_recharge_state(self._player.account_id)
            today = daily_reset.day_index(int(clock.time()))
            for message, body in (("gs2c_recharge_money_list", {"recharge_money_list": rules.money_list(state)}),
                                  ("gs2c_monthly_cards_info", {"cards_data": rules.running_cards(state, today)}),
                                  ("gs2c_first_recharge_award_data", rules.first_offer_info(state, today)),
                                  ("gs2c_recharge_module_data", rules.recharge_summary(state))):
                self._player.push(message, body)
            if card_update is not None:
                self._player.push("gs2c_monthly_card_info_update", {"card_data": rules.card_info(state, card_update, today)})
            self._player.log(f"[gate] pushed recharge state (total {state.get('money', 0)}, first_day {state.get('first_day')})")
        except Exception as error:
            self._player.log(f"[gate] push recharge state failed: {error}")

    # Sends every gift pack with how often it was bought in its current window. An error is only logged.
    def push_gift_list(self) -> None:
        try:
            now = int(clock.time())
            entries = []
            for gift_id_text, gift in rules.GIFTS.items():
                gift_id = int(gift_id_text)
                bought = state_store.get_gift_shop_buy_state(self._player.account_id, gift_id)
                count = rules.bought_in_window(bought, gift, now, self._services.period_key)
                entries.append({"gift_id": gift_id, "buy_cnt": count, "state": rules.GIFT_ON_SALE})
            self._player.push("gs2c_gift_shop_list", {"gift_shop_list": entries})
            self._player.log(f"[gate] pushed gs2c_gift_shop_list ({len(entries)} gifts)")
        except Exception as error:
            self._player.log(f"[gate] push gift_shop_list failed: {error}")

    # Mails a notice for each monthly card that ran out, once per run of the card; returns the new mails, not yet announced.
    # Called at login (they are in the mailbox sent next) and at the day change (the caller announces them).
    def mail_expired_cards(self) -> list:
        mails: list = []
        try:
            if not self._player.account_id:
                return mails
            now = int(clock.time())
            state = state_store.get_recharge_state(self._player.account_id)
            due = rules.expired_unmailed_cards(state, daily_reset.day_index(now))
            for card_type, end in due:
                state["cards"][str(card_type)]["expiry_mailed"] = end
                template = rules.CARDS[card_type].get("expire_mail")
                mail = mail_rules.send_template(self._player.account_id, template, now) if template else None
                if mail is not None:
                    mails.append(mail)
                    self._player.log(f"[gate] monthly card {card_type} expired: mail {mail['uuid']} (template {template}) sent")
            if due:
                state_store.save_recharge_state(self._player.account_id, state)
        except Exception as error:
            self._player.log(f"[gate] card expiry mail failed: {error}")
        return mails

    # Client messages

    # "Buying" a top-up or a monthly card: nothing is charged, the product is simply given.
    # The game gets the answer last, after the items and screens.
    def _on_purchase(self, request: Request) -> None:
        key = request.body.get("product_id")
        error_number = REFUSED
        try:
            found = rules.find_product(key)
            today = daily_reset.day_index(int(clock.time()))
            state = state_store.get_recharge_state(self._player.account_id)
            items = None
            if found is None:
                self._player.log(f"[gate] simulate_recharge REFUSED product_id={key!r}: no such money / card product")
            elif found[0] == rules.MONEY_PRODUCT:
                items = rules.buy_money(state, found[1], today, key)
            else:
                items = rules.buy_card(state, found[1], today, key)
                if items is None:
                    self._player.log(f"[gate] simulate_recharge REFUSED product_id={key!r}: monthly card at its day limit")
            if items is not None:
                state_store.save_recharge_state(self._player.account_id, state)
                self._services.grant_items(list(items), source_system_id=NO_SOURCE)
                self.push_recharge_state(state, card_update=found[1] if found[0] == rules.CARD_PRODUCT else None)
                error_number = OK
                self._player.log(f"[gate] c2gs_simulate_recharge {key} -> {found} granted={items}")
        except Exception as error:
            self._player.log(f"[gate] simulate_recharge failed: {error}")
        self._player.reply(request, {"errcode": error_number})

    # Claims the due days of the first top-up offer.
    def _on_claim_first_offer(self, request: Request) -> None:
        error_number = REFUSED
        try:
            state = state_store.get_recharge_state(self._player.account_id)
            items = rules.claim_first_offer(state, daily_reset.day_index(int(clock.time())))
            if items:
                state_store.save_recharge_state(self._player.account_id, state)
                self._services.grant_items(items, source_system_id=NO_SOURCE)
                self.push_recharge_state(state)
                error_number = OK
                self._player.log(f"[gate] c2gs_get_first_recharge_award granted={items}")
            else:
                self._player.log("[gate] get_first_recharge_award REFUSED: nothing claimable")
        except Exception as error:
            self._player.log(f"[gate] get_first_recharge_award failed: {error}")
        self._player.reply(request, {"errcode": error_number})

    # The offer screen's separate daily gift is not offered, so a claim is always refused.
    def _on_claim_first_offer_daily(self, request: Request) -> None:
        self._player.reply(request, {"errcode": REFUSED})

    # Claims a monthly card's reward for today. The answer lists the items; the game shows them itself, so no popup is sent.
    def _on_claim_card_day(self, request: Request) -> None:
        response = {"errcode": REFUSED}
        try:
            card_type = request.body.get("type")
            state = state_store.get_recharge_state(self._player.account_id)
            claimed = None
            if card_type in rules.CARDS:
                claimed = rules.claim_card_day(state, card_type, daily_reset.day_index(int(clock.time())))
            if claimed:
                fixed, drop = claimed
                state_store.save_recharge_state(self._player.account_id, state)
                self._services.grant_items(fixed + drop, source_system_id=NO_SOURCE, popup=False)
                response = {"errcode": OK, "fixed_award": self._awards(fixed), "drop_award": self._awards(drop)}
                self.push_recharge_state(state, card_update=card_type)
                self._player.log(f"[gate] c2gs_sign_monthly_card type={card_type} fixed={fixed} drop={drop}")
            else:
                self._player.log(f"[gate] sign_monthly_card REFUSED type={card_type}: no card / already signed today")
        except Exception as error:
            self._player.log(f"[gate] sign_monthly_card failed: {error}")
        self._player.reply(request, response)

    # Buys a gift pack with in-game currency, or for free where the real game charged money.
    def _on_buy_gift(self, request: Request) -> None:
        gift_id = request.body.get("gift_id")
        try:
            gift = rules.GIFTS.get(str(gift_id))
            now = int(clock.time())
            refusal = self._why_not_buy(gift, gift_id, now)
            if refusal is not None:
                self._player.log(f"[gate] gift_shop_buy REFUSED gift_id={gift_id}: {refusal}")
                self._player.reply(request, {"errcode": REFUSED})
                return
            self._give_gift(gift, gift_id, now)
            self.push_gift_list()
            self._player.reply(request, {"errcode": OK})
        except Exception as error:
            self._player.log(f"[gate] gift_shop_buy failed: {error}")
            self._player.reply(request, {"errcode": REFUSED})

    # Helpers

    # Why the gift cannot be bought now (for the log), or None. The checks run in this order.
    def _why_not_buy(self, gift: Optional[dict], gift_id, now: int) -> Optional[str]:
        if not gift:
            return "no award data"
        if self._services.owns_all_outfits([item_id for item_id, _count in gift.get("items", [])]):
            return "outfit already owned"
        if gift.get("seer_level") and self._services.seer_level() < gift["seer_level"]:
            return f"Seer level below {gift['seer_level']}"
        bought = state_store.get_gift_shop_buy_state(self._player.account_id, gift_id)
        if rules.bought_in_window(bought, gift, now, self._services.period_key) >= gift.get("buy_limit", 1):
            return f"limit reached (BuyLimit={gift.get('buy_limit')} {gift.get('reset_type') or 'lifetime'})"
        cost = gift.get("cost")
        if cost:
            have = state_store.get_res_amounts(self._player.account_id).get(cost[0], 0)
            if have < cost[1]:
                return f"need {cost[1]} of item {cost[0]}, has {have}"
        return None

    # Takes the currency cost, gives the items, records the purchase and counts a money price toward the top-up total.
    def _give_gift(self, gift: dict, gift_id, now: int) -> None:
        cost = gift.get("cost")
        if cost:
            state_store.add_res_amount(self._player.account_id, cost[0], -cost[1])
        items = [(item_id, count) for item_id, count in gift.get("items", [])]
        puzzles = [item_id for item_id, count in items if item_id in item_ids.PUZZLE_IDS for _ in range(count)]
        if puzzles:
            self._services.grant_puzzles(puzzles)
        self._services.grant_items([item for item in items if item[0] not in item_ids.PUZZLE_IDS], source_system_id=NO_SOURCE)
        window = rules.gift_window(gift.get("reset_type"), now, self._services.period_key)
        count = state_store.record_gift_shop_buy(self._player.account_id, gift_id, now, window)
        if gift.get("price"):
            self._count_recharge(gift["price"], now)
        if cost:
            self._services.push_resources()
            self._services.push_resource(cost[0])
        self._player.log(f"[gate] c2gs_gift_shop_buy gift_id={gift_id} '{gift.get('name')}' cost={cost} granted={items} "
                         f"(lifetime count now {count})")

    # Adds a money price to the top-up total and shows the new totals.
    def _count_recharge(self, price: int, now: int) -> None:
        state = state_store.get_recharge_state(self._player.account_id)
        rules.add_money(state, price, daily_reset.day_index(now))
        state_store.save_recharge_state(self._player.account_id, state)
        self.push_recharge_state(state)

    # Items [(id, count)] as a reward message lists them.
    @staticmethod
    def _awards(items: list) -> list:
        return [{"id": item_id, "count": count, "uuid": NO_BAG_ID} for item_id, count in items]
