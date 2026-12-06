# Using up experience books and counting levels, shared by characters and weapons.

import state_store


# Uses up the books a request lists, if the account has them, and returns the experience they give.
# Other items in the list are used up too and give nothing.
def use_books(account_id: str, cost: list, values: dict) -> int:
    experience = 0
    for item in cost:
        item_id, count = item.get("id"), item.get("count", 0)
        if count and state_store.consume_bag_item(account_id, item_id, count):
            experience += values.get(item_id, 0) * count
    return experience


# (new level, experience kept) after spending `experience` from `level` up to the cap.
# At the cap, spare experience is lost.
def gain(level: int, experience: int, cap: int, needed: dict) -> tuple[int, int]:
    while level < cap:
        step = needed.get(level + 1)
        if step is None or experience < step:
            break
        experience -= step
        level += 1
    return level, experience if level < cap else 0
