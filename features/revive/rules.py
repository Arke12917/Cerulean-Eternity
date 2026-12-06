# What reviving costs.

from typing import Optional

from features.revive import data


# The price list of a stage, or None if its heroes cannot be revived.
def price_list(stage: Optional[int]) -> Optional[dict]:
    prices = data.PRICES.get(data.STAGE_PRICES.get(stage))
    return prices if prices and prices.get("cost_id") else None


# The item and total cost of reviving `heroes` heroes after `revived` earlier revives. Each hero is one more revive.
# Revives past the end of the list cost its last price. The item is the first revive's.
# At least one revive is charged, even for no heroes (on the list to check).
def cost(prices: dict, revived: int, heroes: int) -> tuple[int, int]:
    items, amounts = prices["cost_id"], prices["cost_num"]
    item = items[min(revived + 1, len(items)) - 1]
    total = sum(amounts[min(revived + number + 1, len(amounts)) - 1] for number in range(max(1, heroes)))
    return item, total
