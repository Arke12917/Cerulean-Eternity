# Playing Minesweeper: the open tier, revealing and using tiles, battles, settling a run and its rewards.

import random
from typing import Optional

import clock
import state_store
from features.minesweeper import data, floors


# The event's battle stages, in the form the gate's single-stage routes take.
def routes() -> dict:
    return {battle["epi_id"]: dict(
        tower_id=battle["tower_id"], floor_id=battle["floor_id"], room_num=battle["room_num"],
        room_id=battle["room_id"], cur_tp_dir=0, star_conditions=[], scene_logic=battle["scene_logic"],
        minesweeper_battle=True) for battle in data.TABLE["battles"]}


# The tier group open now, the latest to start if several are, or None outside the event.
def active_group(now: Optional[float] = None) -> Optional[int]:
    now = clock.time() if now is None else now
    event = data.TABLE["activity"]
    if not event["open_time"] <= now <= event["stop_time"]:
        return None
    open_now = [group for group in event["groups"] if group["begin"] <= now <= group["end"]]
    return max(open_now, key=lambda group: group["begin"])["group_id"] if open_now else None


# The group's tier for a Seer level: the highest it has reached, or the first.
def tier_for(group_id: int, seer_level: int) -> int:
    tiers = sorted((c for c in data.CHAPTERS.values() if c["group_id"] == group_id), key=lambda c: c["level"])
    reached = tiers[0]
    for tier in tiers:
        if seer_level >= tier["level"]:
            reached = tier
    return reached["id"]


# The account's saved event progress.
def load(account_id: str) -> dict:
    saved = state_store.load_profile(account_id).get("minesweeper") or {}
    return {"tiers": dict(saved.get("tiers") or {})}


# Saves it.
def save(account_id: str, saved: dict) -> None:
    state_store.update_profile(account_id, minesweeper=saved)


# One tier's progress, created empty on first use: score for knowledge levels, best score, claims and the run.
def tier_state(saved: dict, chapter_id: int) -> dict:
    return saved["tiers"].setdefault(str(chapter_id), {"knowledge": 0, "history": 0, "claimed": [], "run": None})


# The tier shown: the one with a run in progress, else the one for the Seer level.
def current_chapter(saved: dict, group_id: int, seer_level: int) -> int:
    for chapter in data.CHAPTERS.values():
        if chapter["group_id"] == group_id and (saved["tiers"].get(str(chapter["id"])) or {}).get("run"):
            return chapter["id"]
    return tier_for(group_id, seer_level)


# A tier as the game receives it, with the floor's tiles unless not wanted.
def entry(chapter_id: int, progress: dict, with_tiles: bool = True) -> dict:
    run = progress.get("run")
    body = {"chapter_id": chapter_id, "knowledge_level_score": progress["knowledge"],
            "history_max_score": progress["history"], "gained_score_award_id": list(progress["claimed"]),
            "bless_list": list(run["bless"]) if run else [], "floor_idx": run["floor"] if run else 0,
            "blood_count": run["hp"] if run else 0, "gold_count": run["gold"] if run else 0,
            "cur_score": run["score"] if run else 0, "record_buddy": list(run["record_buddy"]) if run else [],
            "is_open_all_grid": bool(run and run["open_all"])}
    if run and with_tiles:
        body["grids"] = [dict(tile) for tile in run["grids"]]
    return body


# Starts a run on floor 1. The keys are part of saved accounts.
def start_run(progress: dict, chapter_id: int, rng: random.Random = None) -> dict:
    progress["run"] = {"floor": 1, "hp": data.HP_MAX, "gold": 0, "score": 0, "bless": [], "record_buddy": [],
                       "open_all": False, "grids": floors.build(chapter_id, 1, [], rng)}
    return progress["run"]


# The tile at `index` (from 1), or None.
def _tile(run: dict, index: int) -> Optional[dict]:
    if run and 1 <= index <= len(run["grids"]):
        return run["grids"][index - 1]
    return None


# Reveals a hidden tile. Returns (answer, changed tiles).
def open_tile(run: dict, index: int) -> tuple[int, list]:
    tile = _tile(run, index)
    if not tile or tile["state"] != data.HIDDEN:
        return data.REFUSED, []
    tile["state"] = data.SHOWN
    return 0, []


# Whether a blessing has a free slot of its quality, and is not already held unless it can repeat.
def _slot_free(run: dict, blessing_id: int) -> bool:
    quality = data.BLESSINGS[blessing_id]["quality"]
    held = sum(1 for held_id in run["bless"] if data.BLESSINGS[held_id]["quality"] == quality)
    return held < data.QUALITY_LIMITS[quality] and (data.BLESSINGS[blessing_id]["can_repeat"]
                                                    or blessing_id not in run["bless"])


# Revealed battles not yet won.
def monsters_left(run: dict) -> int:
    return sum(1 for tile in run["grids"]
               if floors.tile_type(tile["grid_id"]) in data.BATTLE_TILES and tile["state"] == data.SHOWN)


# Takes an item tile's gold, stamina or score.
def _apply_item(run: dict, kind: int, amount: int) -> None:
    if kind == data.ITEM_GOLD:
        run["gold"] += amount
    elif kind == data.ITEM_HEALTH:
        run["hp"] = min(data.HP_MAX, run["hp"] + amount)
    elif kind == data.ITEM_SCORE:
        run["score"] += amount


# Buys shop item `item_id` from a shop tile whose row is `shop_row`. Returns (answer, changed tiles).
def _buy(run: dict, tile: dict, shop_row: dict, item_id: int) -> tuple[int, list]:
    item = next((item for item in data.TABLE["shop"][str(shop_row["args"][0])] if item["id"] == item_id), None)
    if item is None or item_id in tile["buy_shop_id"] or run["gold"] < item["cost"]:
        return data.CANNOT_TAKE, []
    if item["award_type"] == data.SHOP_BLESSING:
        pairs = tile["args"]    # (shop item, blessing) pairs drawn when the floor was built
        blessing = next((pairs[i + 1] for i in range(0, len(pairs), 2) if pairs[i] == item_id), 0)
        if not blessing or not _slot_free(run, blessing):
            return data.NO_BLESSING_SLOT, []
        run["bless"].append(blessing)
    elif item["award_type"] == data.SHOP_GOLD:
        run["gold"] += item["award_param"]
    elif item["award_type"] == data.SHOP_HEALTH:
        run["hp"] = min(data.HP_MAX, run["hp"] + item["award_param"])
    elif item["award_type"] == data.SHOP_SCORE:
        run["score"] += item["award_param"]
    run["gold"] -= item["cost"]
    tile["buy_shop_id"].append(item_id)
    return 0, [tile]


# Uses a revealed tile: an item, a blessing, a shop purchase (`wanted` names the item) or the exit.
# Returns (answer, changed tiles, whether a new floor was built). A run out of stamina cannot use tiles.
def use_tile(chapter_id: int, run: dict, index: int, wanted: list) -> tuple[int, list, bool]:
    tile = _tile(run, index)
    if not tile or tile["state"] == data.HIDDEN or run["hp"] <= 0:
        return data.REFUSED, [], False
    row = data.TILES.get(tile["grid_id"])
    kind = row["type"] if row else data.EMPTY
    if kind == data.ITEM and tile["state"] == data.SHOWN:
        _apply_item(run, row["args"][0], row["args"][1])
        tile["state"] = data.USED
        return 0, [tile], False
    if kind == data.BLESSING and tile["state"] == data.SHOWN:
        blessing = tile["args"][0] if tile["args"] else 0
        if not blessing or not _slot_free(run, blessing):
            return data.CANNOT_TAKE, [], False
        run["bless"].append(blessing)
        tile["state"] = data.USED
        return 0, [tile], False
    if kind == data.SHOP:
        return (*_buy(run, tile, row, (wanted or [0])[0]), False)
    if kind == data.EXIT:
        if monsters_left(run):
            return data.MONSTERS_LEFT, [], False
        run["score"] += row.get("score") or 0
        run["floor"] += 1
        run.update(record_buddy=[], open_all=False, grids=floors.build(chapter_id, run["floor"], run["bless"]))
        return 0, [], True
    return data.REFUSED, [], False


# Reveals every tile and takes every item. Returns the tiles that changed.
def open_all(run: dict) -> list:
    changed = []
    for tile in run["grids"]:
        before = (tile["state"], tile["grid_id"])
        if tile["state"] == data.HIDDEN:
            tile["state"] = data.SHOWN
        row = data.TILES.get(tile["grid_id"])
        if row and row["type"] == data.ITEM and tile["state"] == data.SHOWN:
            _apply_item(run, row["args"][0], row["args"][1])
            tile["state"] = data.USED
        if before != (tile["state"], tile["grid_id"]):
            changed.append(tile)
    run["open_all"] = True
    return changed


# Gives up a held blessing.
def remove_blessing(run: dict, blessing_id: int) -> int:
    if blessing_id in run["bless"]:
        run["bless"].remove(blessing_id)
        return 0
    return data.REFUSED


# Rebuilds the current floor, restoring stamina if it ran out.
def reset_floor(chapter_id: int, run: dict, rng: random.Random = None) -> None:
    if run["hp"] <= 0:
        run["hp"] = data.HP_MAX
    run.update(record_buddy=[], open_all=False, grids=floors.build(chapter_id, run["floor"], run["bless"], rng))


# The stamina a battle costs for how long it took: the table's last threshold reached.
def time_cost(elapsed: float) -> int:
    cost = 0
    for threshold, stamina in data.TABLE["misc"]["stamina_sub"]:
        if elapsed >= threshold:
            cost = stamina
    return cost


# Wins the battle on a tile, which turns into one of its drops. Returns (changed tiles, stamina spent).
# It costs stamina, more for characters already used this floor, and scores, with a bonus for speed.
def battle_won(chapter_id: int, run: dict, index: int, elapsed: Optional[float], team: list,
               rng: random.Random = None) -> tuple[list, int]:
    rng = rng or random.Random()
    tile = _tile(run, index)
    row = data.TILES.get(tile["grid_id"]) if tile else None
    if not tile or not row or row["type"] not in data.BATTLE_TILES or tile["state"] != data.SHOWN:
        return [], 0
    tired = sum(1 for character in team if character in run["record_buddy"])
    cost = time_cost(elapsed or 0) + data.REPEAT_COST * tired
    run["hp"] = max(0, run["hp"] - cost)
    run["record_buddy"] += [character for character in team if character not in run["record_buddy"]]
    run["score"] += row.get("score") or 0
    if row.get("award_time") and row.get("award_score") and elapsed is not None and elapsed < row["award_time"]:
        run["score"] += int((row["award_time"] - elapsed) / row["award_time"] * row["award_score"])
    if row["drop"]:
        dropped = rng.choices([tile_id for tile_id, _w in row["drop"]], weights=[w for _t, w in row["drop"]])[0]
        tile = floors.new_tile(index, dropped, data.CHAPTERS[chapter_id], run["bless"], rng)
        tile["state"] = data.SHOWN
        run["grids"][index - 1] = tile
    else:
        tile["state"] = data.USED
    return [tile], cost


# The tier's knowledge level for a total score: the highest reached among those already started.
def knowledge_level(chapter_id: int, score: int, now: Optional[float] = None) -> dict:
    now = clock.time() if now is None else now
    levels = data.TABLE["levels"][str(data.CHAPTERS[chapter_id]["knowledge_level_id"])]
    reached = levels[0]
    for level in levels:
        if score >= level["need_score"] and (not level.get("start") or level["start"] <= now):
            reached = level
    return reached


# The (skill, level) pairs a battle gets. The tier's and knowledge level's skills come first, at level 1.
# Then each blessing held gives its skill, at a level equal to how many are held.
def battle_skills(chapter_id: int, progress: dict) -> list:
    plain = [data.CHAPTERS[chapter_id]["buff_id"]] + list(knowledge_level(chapter_id, progress["knowledge"])["buffs"])
    skills = [(int(skill), 1) for skill in plain if skill]
    copies: dict = {}
    for blessing in (progress.get("run") or {}).get("bless", []):
        for skill in data.BLESSINGS[blessing]["magic"]:
            if skill:
                copies[int(skill)] = copies.get(int(skill), 0) + 1
    return skills + [(skill, min(count, data.TOP_SKILL_LEVEL)) for skill, count in copies.items()]


# Every blessing skill once at `level`, for a developer switch.
def all_blessing_skills(level: int = 1) -> list:
    skills = []
    for blessing in sorted(data.BLESSINGS):
        for skill in data.BLESSINGS[blessing]["magic"]:
            if skill and (int(skill), level) not in skills:
                skills.append((int(skill), level))
    return skills


# Ends the run, adding its score to the tier's records. Returns the score, or None without a run.
def settle(progress: dict) -> Optional[int]:
    run = progress.get("run")
    if not run:
        return None
    score = run["score"]
    progress["best_floor"] = max(progress.get("best_floor", 0), run["floor"])
    progress["history"] = max(progress["history"], score)
    progress["knowledge"] += score
    progress["run"] = None
    return score


# Claims every score reward the best score has reached. Returns the (item, count) rewards.
def claim_score_awards(chapter_id: int, progress: dict) -> list:
    items = []
    for row in data.TABLE["score_awards"][str(data.CHAPTERS[chapter_id]["score_award_id"])]:
        if row["need_score"] <= progress["history"] and row["key_id"] not in progress["claimed"]:
            progress["claimed"].append(row["key_id"])
            items += [tuple(item) for item in row["items"]]
    return items
