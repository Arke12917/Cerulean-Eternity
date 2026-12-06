# The challenge modes of an account: compendium, infinite and boss modes, ex and material points, hero lessons.

from typing import Optional
from saved_fields import SavedDict, SavedIds
from account_data.base import _load_profiles, _lock, _save_profiles


# Saves the clear time `elapsed_seconds` of the EX point `point_id` when it is the shortest so far.
# A time that is not shorter than the saved one changes nothing.
def mark_ex_point_progress(account_id: str, point_id: int, elapsed_seconds: float) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        best_times = acct.setdefault("ex_point_best_time", {})
        key = str(point_id)
        existing = best_times.get(key)
        if existing is None or elapsed_seconds < existing:
            best_times[key] = elapsed_seconds
            _save_profiles(data)


# The shortest clear time of the EX point `point_id`, or None when it was never cleared.
def get_ex_point_best_time(account_id: str, point_id: int) -> Optional[float]:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        best_times = acct.get("ex_point_best_time") or {}
        return best_times.get(str(point_id))


# Adds the positions in `finished_positions` to those finished in the material stage `material_id`.
# Nothing is saved when the list is empty or holds no new position.
def mark_material_point_progress(account_id: str, material_id: int, finished_positions: list) -> None:
    account_id = str(account_id)
    finished_positions = [int(p) for p in (finished_positions or [])]
    if not finished_positions:
        return
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        store = acct.setdefault("material_point_stars", {})
        key = str(material_id)
        existing = set(store.get(key) or [])
        merged = existing | set(finished_positions)
        if merged != existing:
            store[key] = sorted(merged)
            _save_profiles(data)


# The positions the account finished in the material stage `material_id`, as a new list.
def get_material_point_stars(account_id: str, material_id: int) -> list:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        store = acct.get("material_point_stars") or {}
        return list(store.get(str(material_id)) or [])


# The collections in the account's compendium, as a table from collection id to a copy of its row.
# The row says whether the red "new" dot of the collection still shows.
def get_compendium(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        return {int(k): dict(v) for k, v in ((data.get(account_id) or {}).get("compendium") or {}).items()}


# Adds the collection `collection_id` to the compendium with its red "new" dot showing.
# Returns False, and changes nothing, when the account had it already.
def compendium_add(account_id: str, collection_id) -> bool:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        comp = acct.setdefault("compendium", {})
        if str(collection_id) in comp:
            return False
        comp[str(collection_id)] = {"red": True}
        _save_profiles(data)
        return True


# Turns off the red "new" dot of the collections in `collection_ids`, which is one id, a list, or None for all of them.
# Returns the ids whose dot was turned off.
def compendium_clear_red(account_id: str, collection_ids=None):
    account_id = str(account_id)
    if isinstance(collection_ids, int):
        collection_ids = [collection_ids]
    with _lock:
        data = _load_profiles()
        comp = (data.get(account_id) or {}).get("compendium") or {}
        cleared = []
        for k, v in comp.items():
            if v.get("red") and (collection_ids is None or int(k) in collection_ids):
                v["red"] = False
                cleared.append(int(k))
        if cleared:
            _save_profiles(data)
        return cleared


# Saves the score `score` of the Infinite tier `tier_id` with its clear time, coefficient and squad `buddys`.
# Only a higher score than the saved one replaces it, so the best run is kept.
def mark_infinite_score(account_id: str, tier_id: int, score: int, fight_time: int = 0, coeff: float = 1.0,
                        buddys: Optional[list] = None) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        store = acct.setdefault("infinite_scores", {})
        key = str(tier_id)
        cur = store.get(key) or {}
        if int(score) > int(cur.get("score") or 0):
            store[key] = {
                "score": int(score),
                "fight_time": int(fight_time),
                "coeff": float(coeff),
                "buddys": [
                    {
                        "pos": int(b.get("pos", 0)),
                        "buddy_id": int(b.get("buddy_id", 0)),
                        "power": int(b.get("power", 0)),
                        "fashion": int(b.get("fashion", 0)),
                        **({"pot": int(b["pot"])} if b.get("pot") is not None else {}),
                    }
                    for b in (buddys or [])
                ],
            }
            _save_profiles(data)


# The best Infinite score of each tier, as a table from tier id to a copy of its record.
def get_infinite_scores(account_id: str) -> dict:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        return {k: dict(v) for k, v in (acct.get("infinite_scores") or {}).items()}


# Records a claimed Infinite task; it saves only when the id is new, so a task is never claimed twice.
mark_infinite_task_claimed = SavedIds("infinite_tasks_claimed").claim
# The ids of the Infinite tasks the account claimed, as a new list.
get_infinite_tasks_claimed = SavedIds("infinite_tasks_claimed").listed


# Saves the Infinite run in progress: its tier, the floor, the score and time so far, the coefficient and the entry ids.
# It replaces any earlier run in progress, so only one run is kept for each account.
def set_infinite_active_run(account_id: str, tier_id: int, floor_idx: int, cum_score: int,
                            cum_time: int, coeff: float, entry_ids: list) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        acct["infinite_active_run"] = {
            "tier_id": int(tier_id),
            "floor_idx": int(floor_idx),
            "cum_score": int(cum_score),
            "cum_time": int(cum_time),
            "coeff": float(coeff),
            "entry_ids": [int(e) for e in (entry_ids or [])],
        }
        _save_profiles(data)


# A copy of the Infinite run in progress, or None when there is none.
def get_infinite_active_run(account_id: str) -> Optional[dict]:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        run = acct.get("infinite_active_run")
        return dict(run) if run else None


# Saves the potential limits `limits` of the Infinite run, as whole numbers.
# They belong to the run in progress and are dropped together with it.
def set_infinite_pot(account_id: str, limits: dict) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        acct["infinite_pot"] = {str(int(k)): int(v) for k, v in (limits or {}).items()}
        _save_profiles(data)


# The potential limits saved for the Infinite run, or None when none were saved.
def get_infinite_pot(account_id: str) -> Optional[dict]:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        snap = (data.get(account_id) or {}).get("infinite_pot")
        return None if snap is None else {int(k): int(v) for k, v in snap.items()}


# Drops the Infinite run in progress together with its potential limits.
# Nothing is saved when neither existed.
def clear_infinite_active_run(account_id: str) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.get(account_id) or {}
        dropped = acct.pop("infinite_active_run", None) is not None
        if acct.pop("infinite_pot", None) is not None:
            dropped = True
        if dropped:
            _save_profiles(data)


# A copy of the progress of the hero tutorials, as a table from tutorial point to the highest floor cleared.
get_buddy_teach_progress = SavedDict("buddy_teach_progress").shallow_copy


# Saves that floor `floor_idx` of the hero tutorial `teach_point_epi` was cleared.
# Only a higher floor than the saved one replaces it.
def mark_buddy_teach_floor(account_id: str, teach_point_epi: int, floor_idx: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        store = acct.setdefault("buddy_teach_progress", {})
        key = str(teach_point_epi)
        if int(floor_idx) > int(store.get(key, 0)):
            store[key] = int(floor_idx)
            _save_profiles(data)


# A copy of the shortest clear time of each boss challenge, by boss id.
get_boss_fight_pass_times = SavedDict("boss_fight_pass_times").shallow_copy


# Saves the clear time `seconds` of the boss `base_id`.
# It replaces the saved time when there is none, when the saved one is negative or when the new one is shorter.
# The squad that made it is saved with it when `squad` is given.
def mark_boss_fight_pass_time(account_id: str, base_id: int, seconds: int, squad: Optional[list] = None) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        store = acct.setdefault("boss_fight_pass_times", {})
        key = str(base_id)
        cur = store.get(key)
        if cur is None or int(cur) < 0 or int(seconds) < int(cur):
            store[key] = int(seconds)
            if squad is not None:
                acct.setdefault("boss_fight_squads", {})[key] = [
                    {k: int(b[k]) for k in ("pos", "buddy_id", "power", "fashion", "pot") if b.get(k) is not None} for b in squad]
            _save_profiles(data)


# A copy of the progress of each linear challenge, by its id: the stars earned and whether it was passed.
get_linear_progress = SavedDict("linear_progress").shallow_copy


# Adds the stars in the bit mask `star_mask` to the linear challenge `linear_id`, and marks it passed when `passed`.
# Stars and the pass are only added, never taken away, so a worse run cannot lower the result.
def mark_linear_result(account_id: str, linear_id: int, star_mask: int, passed: bool = True) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        store = acct.setdefault("linear_progress", {})
        key = str(linear_id)
        cur = store.get(key) or {}
        new_star = int(cur.get("star", 0)) | int(star_mask)
        new_passed = bool(cur.get("passed")) or bool(passed)
        if new_star != int(cur.get("star", 0)) or new_passed != bool(cur.get("passed")):
            store[key] = {"star": new_star, "passed": new_passed}
            _save_profiles(data)


# The ids of the linear star rewards the account claimed, as a new list.
get_linear_star_claims = SavedIds("linear_star_claims").listed


# Records that the star reward `star_id` was claimed.
# A reward already recorded is not added again.
def mark_linear_star_claim(account_id: str, star_id: int) -> None:
    account_id = str(account_id)
    with _lock:
        data = _load_profiles()
        acct = data.setdefault(account_id, {})
        store = acct.setdefault("linear_star_claims", [])
        if int(star_id) not in store:
            store.append(int(star_id))
            _save_profiles(data)
