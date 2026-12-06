# Exchanges on the game server: currency exchanges and exchange shop purchases.

from typing import Callable, NamedTuple, Optional

from features.wardrobe import outfits
import state_store
from core import awards, item_ids
from core.confirm import OK
from core.connection import Connection
from core.router import Request, Router
from features.exchange import rules

# The "refused" answer. Only 0 is in the game's error table, so the game shows no message.
REFUSED = 1


# What exchanges use of other features.
class ExchangeServices(NamedTuple):
    weapon_catalog: dict           # weapon item id -> its game data, to tell which goods are weapons
    grant_items: Callable          # gives reward items and shows them
    grant_marks: Callable          # (item ids): creates Ancient Marks
    push_bag: Callable             # resends the bag
    push_resources: Callable       # resends currency amounts
    push_resource: Callable        # (item id): resends one currency
    push_outfits: Callable         # (outfit ids): shows new outfits
    over_key_cap: Callable         # (exchange row, times): whether the Key of Karma would pass its cap


# One player's exchanges.
class Exchange:
    # `player` is the connection; `services` is what exchanges use of others.
    def __init__(self, player: Connection, services: ExchangeServices) -> None:
        self._player = player        # the connection these belong to
        self._services = services    # rewards and pushes

    # Tells `router` which messages are exchanges', so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_exchange_virtual_res", self._on_exchange)
        router.add("c2gs_buy_exchange_goods", self._on_buy)

    # Pushes

    # Sends every shop with its purchase counts, after resetting the ones whose period passed. An error is only logged.
    def push_shop_list(self) -> None:
        try:
            shops = []
            for shop_id in rules.SHOPS:
                self._reset_quotas(shop_id)
                shops.append(rules.shop_entry(self._player.account_id, shop_id))
            self._player.push("gs2c_exchange_shop_list", {"shop_list": shops})
            self._player.log(f"[gate] pushed gs2c_exchange_shop_list "
                             f"({[(s['shop_id'], len(s['goods_list'])) for s in shops]})")
        except Exception as error:
            self._player.log(f"[gate] push exchange_shop_list failed: {error}")

    # Sends each exchange's uses left today, at login. An error is only logged.
    def push_remaining(self) -> None:
        if not self._player.account_id or not rules.EXCHANGES:
            return
        try:
            rows = [{"exchange_id": exchange_id, "remaining_times": rules.remaining(self._player.account_id, exchange_id)}
                    for exchange_id in sorted(rules.EXCHANGES)]
            self._player.push("gs2c_init_exchange_times", {"exchange_info": rows})
        except Exception as error:
            self._player.log(f"[gate] push init_exchange_times failed: {error}")

    # Currency exchange

    # Uses an exchange `consume_times` times. The answer comes after the pushes and says how many uses are left.
    def _on_exchange(self, request: Request) -> None:
        exchange_id = request.body.get("exchange_id")
        times = request.body.get("consume_times") or 0
        row = rules.EXCHANGES.get(exchange_id)
        error_number, left = OK, 0
        if not row:
            error_number = REFUSED
            self._player.log(f"[gate] {request.name} REFUSED: unknown exchange_id={exchange_id}")
        elif self._player.account_id and times > 0:
            error_number, left = self._exchange(request.name, exchange_id, row, times)
        self._player.reply(request, {"errcode": error_number, "remaining_times": left})

    # Makes the exchange. Returns (error number, uses left).
    def _exchange(self, name: str, exchange_id, row: dict, times: int) -> tuple[int, int]:
        account_id = self._player.account_id
        left = rules.remaining(account_id, exchange_id)
        if times > left:
            self._player.log(f"[gate] {name} REFUSED exchange_id={exchange_id}: consume_times={times} > remaining={left}")
            return REFUSED, left
        total = rules.price(row, left, times)
        paid = row["material"][0]    # every price step is paid in the first listed item
        have = rules.owned_amount(account_id, paid)
        if have < total:
            self._player.log(f"[gate] {name} REFUSED exchange_id={exchange_id}: need {total}x item {paid}, has {have}")
            return REFUSED, left
        if self._services.over_key_cap(row, times):
            self._player.log(f"[gate] {name} REFUSED exchange_id={exchange_id}: would pass the Key of Karma cap")
            return REFUSED, left
        self._pay(paid, total)
        self._receive(int(row["target_id"]), int(row["count"]) * times)
        if paid != rules.STAMINA_ITEM:
            self._services.push_resource(paid)
        rules.record_use(account_id, exchange_id, times)
        left = rules.remaining(account_id, exchange_id)
        self._player.log(f"[gate] {name} OK exchange_id={exchange_id} consume_times={times} spent {total}x item {paid}, "
                         f"remaining_times={left}")
        return OK, left

    # Takes the price and resends where it came from.
    def _pay(self, item_id: int, count: int) -> None:
        rules.pay(self._player.account_id, item_id, count)
        if item_id == rules.STAMINA_ITEM:
            return
        if item_id <= item_ids.LAST_CURRENCY_ID:
            self._services.push_resources()
        else:
            self._services.push_bag()

    # Adds the result and resends where it went.
    def _receive(self, item_id: int, count: int) -> None:
        rules.receive(self._player.account_id, item_id, count)
        if item_id == rules.STAMINA_ITEM:
            return
        if item_id <= item_ids.LAST_CURRENCY_ID:
            self._services.push_resources()
            self._services.push_resource(item_id)
        else:
            self._services.push_bag()

    # Exchange shops

    # Buys goods. An unknown shop or goods is answered "success" and nothing happens.
    # An error is only logged, and "success" is still answered (on the list of bugs to fix).
    def _on_buy(self, request: Request) -> None:
        shop_id, goods_id = request.body.get("shop_id"), request.body.get("goods_id")
        bought_count = 0
        try:
            count = request.body.get("buy_cnt") or 1
            if not isinstance(count, int) or count < 1:
                self._player.log(f"[gate] buy_exchange_goods REFUSED shop={shop_id} goods={goods_id}: count {count!r}")
                self._player.reply(request, {"errcode": REFUSED})
                return
            table = rules.SHOPS.get(shop_id)
            row = table.get(goods_id) if table else None
            if row is None:
                self._player.log(f"[gate] {request.name} shop={shop_id} goods={goods_id} -- unimplemented shop/goods, "
                                 f"plain ack only")
            else:
                self._reset_quotas(shop_id)
                reason = rules.goods_refusal(self._player.account_id, shop_id, goods_id, row, count) or self._short_of(row, count)
                if reason:
                    self._player.log(f"[gate] buy_exchange_goods REFUSED shop={shop_id} goods={goods_id}: {reason}")
                    self._player.reply(request, {"errcode": REFUSED})
                    return
                bought_count = self._sell(request.name, shop_id, goods_id, row, count)
        except Exception as error:
            self._player.log(f"[gate] buy_exchange_goods failed: {error}")
        self._player.reply(request, {"errcode": OK, "shop_id": shop_id or 0,
                                     "goods": {"id": goods_id or 0, "buy_cnt": bought_count, "new": False}})

    # "Not enough currency" if the account cannot pay, else None. Goods are always paid from a currency amount.
    def _short_of(self, row: dict, count: int) -> Optional[str]:
        total = row["cost_count"] * count
        balance = state_store.get_res_amounts(self._player.account_id).get(row["cost_id"], 0)
        if balance < total:
            return f"need {total} of item {row['cost_id']}, has {balance}"
        return None

    # Takes the price, gives the goods and sends what changed. Returns how often these goods have been bought.
    def _sell(self, name: str, shop_id, goods_id, row: dict, count: int) -> int:
        account_id = self._player.account_id
        item_id, amount = row["item"], row.get("item_cnt", 1) * count
        cost_item, total = row["cost_id"], row["cost_count"] * count
        state_store.add_res_amount(account_id, cost_item, -total)
        is_outfit = outfits.is_outfit(item_id)
        is_mark = item_id in item_ids.PUZZLE_IDS
        is_weapon = item_id in self._services.weapon_catalog
        if is_weapon:
            self._services.grant_items([(item_id, amount)], source_system_id=awards.NO_SOURCE)
        elif is_mark:
            self._services.grant_marks([item_id] * amount)
        elif is_outfit:
            state_store.add_owned_fashion(account_id, item_id)
        elif item_id <= item_ids.LAST_CURRENCY_ID:
            state_store.add_res_amount(account_id, item_id, amount)
        else:
            state_store.add_bag_item(account_id, item_id, amount)
        bought = state_store.increment_exchange_buy_count(account_id, shop_id, goods_id, count)
        self._player.log(f"[gate] {name} shop={shop_id} goods={goods_id} x{count} for {account_id} -- spent {total} of item "
                         f"{cost_item}, granted {amount}x item {item_id}, buy_cnt now {bought}")
        if not is_outfit and not is_mark:
            self._services.push_bag()
        self._services.push_resources()
        self._services.push_resource(cost_item)
        if item_id <= item_ids.LAST_CURRENCY_ID:
            self._services.push_resource(item_id)
        if is_mark:
            self._player.push("gs2c_award_record", {"award_list": [awards.entry(item_id, amount)],
                                                    "source_system_id": awards.NO_SOURCE})
        elif not is_weapon:    # weapons already showed their own reward window
            self._push_shop_reward(item_id, amount)
        if is_outfit:
            self._services.push_outfits([item_id])
        return bought

    # Resets a shop's passed quota periods.
    def _reset_quotas(self, shop_id) -> None:
        cleared = rules.apply_resets(self._player.account_id, shop_id)
        if cleared:
            self._player.log(f"[gate] exchange shop {shop_id}: reset buy counts of goods {cleared}")

    # Shows a purchase in the shop's reward window. An error is only logged.
    def _push_shop_reward(self, item_id: int, count: int) -> None:
        try:
            self._player.push("gs2c_award_exchange", {
                "award_list": [awards.entry(item_id, count)],
                "exchange_data": [{"exchange_item": rules.ANIMATION_ITEM, "exchange_count": rules.ANIMATION_COUNT,
                                   "award_id": item_id, "award_count": count}]})
            self._player.log(f"[gate] pushed gs2c_award_exchange (item={item_id} x{count})")
        except Exception as error:
            self._player.log(f"[gate] push award_exchange failed: {error}")
