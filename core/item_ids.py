# Which item ids are which, and where a reward of each is saved.

# Ids up to this are currencies, which the player holds as amounts rather than bag items.
LAST_CURRENCY_ID = 999
# Ancient Mark puzzle pieces (the game's ids 980000-989999), which are kept apart from the bag.
PUZZLE_IDS = range(980000, 990000)


# Adds a reward screen's item: a currency (id up to LAST_CURRENCY_ID) to its balance, anything else to the bag.
# The same rule as the main item grant, so the Lost Time Key (21), which banners charge as a currency, can be spent.
# The game's item table marks 21, 22 and 28 as currencies (Type 1). `store` is the account storage module.
def add_screen_reward(store, account_id: str, item_id: int, count: int) -> None:
    if item_id <= LAST_CURRENCY_ID:
        store.add_res_amount(account_id, item_id, count)
    else:
        store.add_bag_item(account_id, item_id, count)
