# Access to the saved account data: the profile, the warehouse and the netdisk, all under the account store's lock.

import account_store


# The account store's lock, held around every read and write of saved data.
# It keeps two threads from changing one account at the same time.
_lock = account_store.LOCK


# The netdisk data of every account, as the account store's view of it.
def _load_all():
    return account_store.netdisk_view()


# Marks the accounts changed in `data` to be written to disk.
# The data is the live view, so this only commits what was already changed.
def _save_all(data) -> None:
    data._commit()


# Saves the netdisk entry `type_id` of an account as the hex of `pack_string`.
# A text is turned into bytes first, and hex keeps the bytes safe inside the JSON file.
def save_netdisk(account_id: str, type_id, pack_string) -> None:
    account_id = str(account_id)
    if isinstance(pack_string, str):
        pack_string = pack_string.encode("utf-8")
    with _lock:
        data = _load_all()
        acct = data.setdefault(account_id, {})
        acct[str(int(type_id))] = pack_string.hex()
        _save_all(data)


# The netdisk entries of an account, each with its type and its bytes.
# An entry that cannot be read is skipped, so one bad entry does not hide the others.
def load_netdisk(account_id: str) -> list:
    account_id = str(account_id)
    with _lock:
        data = _load_all()
    acct = data.get(account_id, {})
    out = []
    for type_str, hex_str in acct.items():
        try:
            out.append({"type": int(type_str), "pack_string": bytes.fromhex(hex_str)})
        except (ValueError, TypeError):
            continue
    return out


# The profiles of every account, as the account store's view of them.
def _load_profiles():
    return account_store.profiles_view()


# Marks the accounts changed in `data` to be written to disk.
# The data is the live view, so this only commits what was already changed.
def _save_profiles(data) -> None:
    data._commit()


# The saved profile of an account, or an empty one when it has none.
# It is the live saved data, so a caller only reads it and changes it through update_profile.
def load_profile(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
    return data.get(account_id, {})


# Sets each of `fields` on the profile of an account and saves it.
def update_profile(account_id: str, **fields) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        acct.update(fields)
        _save_profiles(data)


# The warehouses of every account, as the account store's view of them.
def _load_warehouses():
    return account_store.warehouses_view()


# Marks the accounts changed in `data` to be written to disk.
# The data is the live view, so this only commits what was already changed.
def _save_warehouses(data) -> None:
    data._commit()


# The warehouse of an account in `data`, created when it has none.
# A new one holds no weapon instances, hands out instance id 1 next and has nothing equipped.
def _get_account_warehouse(data: dict, account_id: str) -> dict:
    return data.setdefault(str(account_id), {"instances": {}, "next_instance_id": 1, "equipped": {}})
