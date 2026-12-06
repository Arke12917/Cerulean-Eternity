# The levels and passes of an account: battle pass, achievements, retrieval, weekly, hard mode, trial, seer and assist points.

from saved_fields import SavedRecord
from account_data.base import _load_profiles, _lock, _save_profiles, load_profile


# A separate copy of the account's new player privilege claims: privilege id as text -> when it was last claimed.
get_privilege_claims = SavedRecord("privilege_claims").deep_copy
# Stores `value` as the account's whole table of privilege claims.
set_privilege_claims = SavedRecord("privilege_claims").replace


# A copy of the account's saved battle pass state, or an empty one when it has none.
def get_battle_pass(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        return dict((data.get(account_id) or {}).get("battle_pass") or {})


# Stores `value` as the account's whole battle pass state.
set_battle_pass = SavedRecord("battle_pass").replace
# A separate copy of the account's achievements state; nothing changes until set_achievements.
get_achievements = SavedRecord("achievements").deep_copy
# Stores `value` as the account's whole achievements state.
set_achievements = SavedRecord("achievements").replace
# A separate copy of the account's retrieval (gacha) state; nothing changes until set_retrieval.
get_retrieval = SavedRecord("retrieval").deep_copy
# Stores `value` as the account's whole retrieval (gacha) state.
set_retrieval = SavedRecord("retrieval").replace


# A separate copy of the account's weekly state; nothing changes until set_weekly.
get_weekly = SavedRecord("weekly").deep_copy
# Stores `value` as the account's whole weekly state.
set_weekly = SavedRecord("weekly").replace
# A separate copy of the account's hard mode state; nothing changes until set_hardmode.
get_hardmode = SavedRecord("hardmode").deep_copy
# Stores `value` as the account's whole hard mode state.
set_hardmode = SavedRecord("hardmode").replace
# A separate copy of the account's trial state; nothing changes until set_trial.
get_trial = SavedRecord("trial").deep_copy
# Stores `value` as the account's whole trial state.
set_trial = SavedRecord("trial").replace


# The seer record in the account's data `acct`.
# A missing record is created at level 1 with no experience, so every caller can read both fields.
def _seer_rec(acct: dict) -> dict:
    rec = acct.setdefault("seer", {})
    rec.setdefault("lv", 1)
    rec.setdefault("exp", 0)
    return rec


# The seer level and experience of the account, level 1 with no experience when it has none.
# The arguments `need_exp` and `max_level` are not used here; callers pass them as they do to the other seer functions.
def get_seer(account_id: str, need_exp: dict, max_level: int) -> dict:
    with _lock:
        acct = _load_profiles().get(str(account_id)) or {}
        rec = acct.get("seer") or {}
        return {"lv": int(rec.get("lv") or 1), "exp": int(rec.get("exp") or 0)}


# Adds `amount` experience to the account and levels it up while the experience reaches what the next level needs.
# `need_exp` lists that need for each level and `max_level` is the highest level; at the highest level the experience is 0.
# Returns the old level, the new level and the experience.
def add_seer_exp(account_id: str, amount: int, need_exp: dict, max_level: int) -> dict:
    with _lock:
        data = _load_profiles()
        rec = _seer_rec(data.setdefault(str(account_id), {}))
        old_lv = int(rec["lv"])
        lv, exp = old_lv, int(rec["exp"]) + max(0, int(amount))
        while lv < max_level and exp >= need_exp[lv]:
            exp -= need_exp[lv]
            lv += 1
        if lv >= max_level:
            exp = 0
        rec["lv"], rec["exp"] = lv, exp
        _save_profiles(data)
        return {"old_lv": old_lv, "lv": lv, "exp": exp}


# Sets the seer level to `lv`, kept between 1 and `max_level`, and the experience to `exp`.
# The experience is kept below what the level needs in `need_exp`, and is 0 at the highest level.
# Returns the old level, the new level and the experience.
def set_seer(account_id: str, lv, exp, need_exp, max_level) -> dict:
    with _lock:
        data = _load_profiles()
        rec = _seer_rec(data.setdefault(str(account_id), {}))
        old_lv = int(rec["lv"])
        rec["lv"] = max(1, min(int(lv), max_level))
        rec["exp"] = 0 if rec["lv"] >= max_level else max(0, min(int(exp), need_exp[rec["lv"]] - 1))
        _save_profiles(data)
        return {"old_lv": old_lv, "lv": rec["lv"], "exp": rec["exp"]}


# A separate copy of the account's experience state; nothing changes until set_experience.
get_experience = SavedRecord("experience").deep_copy
# Stores `value` as the account's whole experience state.
set_experience = SavedRecord("experience").replace


# The account's assist point record for the day `day`, created when it has none.
# When a new day has begun, the points earned on the earlier day count as owed, so the next settlement pays them.
def _assist_points_roll(acct: dict, day: int) -> dict:
    rec = acct.setdefault("assist_points", {"day": day, "earned": 0, "owed": 0, "yesterday": 0})
    if rec["day"] != day:
        rec["owed"] += rec["earned"]
        rec.update(day=day, earned=0, yesterday=0)
    return rec


# Adds up to `amount` assist points earned on `day`, but never more than `limit` for that day.
# Returns how many points were added.
def assist_points_credit(account_id: str, day: int, amount: int, limit: int) -> int:
    with _lock:
        data = _load_profiles()
        rec = _assist_points_roll(data.setdefault(str(account_id), {}), day)
        got = max(0, min(int(amount), int(limit) - rec["earned"]))
        rec["earned"] += got
        _save_profiles(data)
        return got


# Pays out the assist points owed from earlier days.
# Returns the points paid now and the running total paid out on `day`.
def assist_points_settle(account_id: str, day: int) -> tuple:
    with _lock:
        data = _load_profiles()
        rec = _assist_points_roll(data.setdefault(str(account_id), {}), day)
        paid = rec["owed"]
        if paid:
            rec["owed"] = 0
            rec["yesterday"] += paid
        _save_profiles(data)
        return paid, rec["yesterday"]


# How many times the account used the support counter `key` on `day`; 0 when its last use was on another day.
# Different keys count apart, so different kinds of use do not share a limit.
def assist_uses_today(account_id: str, day: int, key: str = "assist_uses") -> int:
    rec = (load_profile(account_id).get(key) or {})
    return int(rec.get("count") or 0) if rec.get("day") == day else 0


# Counts one more use of the support counter `key` on `day` and returns the new count.
# A counter from another day starts again at 1.
def assist_uses_add(account_id: str, day: int, key: str = "assist_uses") -> int:
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(str(account_id), {})
        rec = acct.get(key) or {}
        n = (int(rec.get("count") or 0) if rec.get("day") == day else 0) + 1
        acct[key] = {"day": day, "count": n}
        _save_profiles(data)
        return n
