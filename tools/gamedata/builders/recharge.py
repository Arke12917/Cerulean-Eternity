# Builds gate/data/recharge_products.json: the Rune Stone top-ups, the monthly card and the first-recharge awards.
# The tables come from the client's own config, read through configtree.py; the file is written below the gate folder that build.py names.
from typing import Any, Dict, Iterator, List, Optional
import json
import os

import configtree

# The file this builder writes.
OUT = os.path.join(configtree.ROOT, "gate", "data", "recharge_products.json")
# What the file says about itself.
COMMENT = ("Config-derived by tools/gamedata/builders/recharge.py. money: recharge.recharge_money (first buy of a product = item + first bonus, later = item + extra bonus; "
           "price counts toward recharge_money). card: recharge.monthly_card (buy_award = NormalAwardGroupId, granted on every purchase; daily_award = award.award[DailyAwardId], "
           "what the card UI promises; drop = DropId layer, one weighted cell per daily sign-in). first: recharge.firse_recharge_award days (1..N after the first qualifying "
           "recharge, CumulativeMoney threshold from firse_recharge_common_define).")


# The number in field `name` of `row`, or `default` when the row has none.
def num(row: Dict[str, Any], name: str, default: int = 0) -> int:
    value = row.get(name)
    return int(float(value)) if value is not None else default


# The store keys (the price points the client sells the product under) of `row`: the values of its `sdkkey` table.
def store_keys(row: Dict[str, Any]) -> List[str]:
    return [str(value) for _, value in sorted((row.get("sdkkey") or {}).items())]


# The cells of a drop layer table: every entry below `layer` that has a CellId, in table order.
def cells_of(layer: Any) -> Iterator[Dict[str, Any]]:
    if isinstance(layer, dict):
        if "CellId" in layer:
            yield layer
        else:
            for _, child in sorted(layer.items(), key=lambda item: str(item[0])):
                yield from cells_of(child)


# Builds the file's three sections.
def build() -> Dict[str, Any]:
    awards = configtree.load_table("XLS/award/award.lua")
    groups = configtree.load_table("XLS/award/award_group.lua")

    # [item id, count] of the award row `award_id`, or None when there is none.
    def award_row(award_id: int) -> Optional[List[int]]:
        row = awards.get(award_id)
        return [num(row, "ItemId"), num(row, "Num")] if row else None

    # The [item id, count] pairs of the award group `group_id`.
    def group(group_id: int) -> List[List[int]]:
        return [award_row(member) for _, member in sorted((groups.get(group_id) or {}).items()) if member and award_row(member)]

    money = {}
    for key, row in configtree.load_table("XLS/recharge/recharge_money.lua").items():
        money[str(key)] = {"keys": store_keys(row), "price": num(row, "ShowPrice"), "item": [num(row, "ItemId"), num(row, "ItemNum")],
                           "first": num(row, "FirstItemNum"), "extra": num(row, "ExtraItemNum"),
                           "first_item": num(row, "FirstItemId"), "extra_item": num(row, "ExtraItemId")}
    layers = configtree.load_table("XLS/drop/drop_layer.lua")
    bases = configtree.load_table("XLS/drop/drop_layer_base.lua")
    card = {}
    for key, row in configtree.load_table("XLS/recharge/monthly_card.lua").items():
        cells = [{"item": num(bases[cell["CellId"]], "ItemId"), "min": num(bases[cell["CellId"]], "MinCount"), "max": num(bases[cell["CellId"]], "MaxCount"),
                  "weight": num(cell, "Probability")} for cell in cells_of(layers[num(row, "DropId")])]
        card[str(num(row, "Type"))] = {"keys": store_keys(row), "price": num(row, "ShowPrice"), "duration": num(row, "Duration"), "limit": num(row, "Limit"),
                                       "expire_mail": num(row, "ExpireMailId"), "buy_award": group(num(row, "NormalAwardGroupId")),
                                       "daily_award": award_row(num(row, "DailyAwardId")), "drop": cells}
    first: Dict[str, Any] = {"days": {str(key): group(num(row, "AwardId")) for key, row in configtree.load_table("XLS/recharge/firse_recharge_award.lua").items()}}
    common = configtree.load_table("XLS/recharge/firse_recharge_common_define.lua")[1]
    first["cumulative_money"] = num(common, "CumulativeMoney")
    first["free_day_reward"] = [num(common, "RewardDay"), num(common, "RewardId")]
    return {"_comment": COMMENT, "money": money, "card": card, "first": first}


if __name__ == "__main__":
    data = build()
    with open(OUT, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=1)
    print(len(data["money"]), "money products,", len(data["card"]), "cards ->", OUT)
