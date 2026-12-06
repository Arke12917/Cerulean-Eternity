# Building a Minesweeper floor: where tiles go, what battles and blessings they hold.
# Random numbers are drawn in the order below, so the same seed builds the same floor.

import random

from features.minesweeper import data


# The type of a tile id; unknown ids are empty.
def tile_type(tile_id: int) -> int:
    row = data.TILES.get(tile_id)
    return row["type"] if row else data.EMPTY


# A blessing from a pool: a quality picked by `weights` (for qualities 1 on), then a blessing of it by pool weight.
# If none of that quality can be offered, any can. Blessings that cannot repeat are skipped if held. 0 if none.
def roll_blessing(weights: list, pool_id: int, held: list, rng: random.Random) -> int:
    pool = data.TABLE["bless_pools"][str(pool_id)]

    # The (blessing, weight) pairs of a quality, or of any quality.
    def offered(quality) -> list:
        return [(blessing, weight) for blessing, weight in pool
                if (quality is None or data.BLESSINGS[blessing]["quality"] == quality)
                and (data.BLESSINGS[blessing]["can_repeat"] or blessing not in held)]

    qualities = [(index + 1, weight) for index, weight in enumerate(weights) if weight > 0]
    choices = []
    if qualities:
        quality = rng.choices([q for q, _weight in qualities], weights=[weight for _q, weight in qualities])[0]
        choices = offered(quality)
    choices = choices or offered(None)
    if not choices:
        return 0
    return rng.choices([b for b, _weight in choices], weights=[weight for _b, weight in choices])[0]


# A hidden tile at `index` (from 1, row by row). A battle gets a stage and a blessing tile a blessing.
# A shop gets a blessing per blessing item it sells, as (item, blessing) pairs. The keys are part of saved runs.
def new_tile(index: int, tile_id: int, chapter: dict, held: list, rng: random.Random) -> dict:
    tile = {"index": index, "row": (index - 1) // data.COLS + 1, "col": (index - 1) % data.COLS + 1,
            "state": data.HIDDEN, "grid_id": tile_id, "args": [], "buy_shop_id": []}
    row = data.TILES.get(tile_id)
    if row is None:
        return tile
    if row["type"] in data.BATTLE_TILES:
        tile["args"] = [rng.choice(data.TABLE["episode_groups"][str(row["args"][0])])]
    elif row["type"] == data.BLESSING:
        tile["args"] = [roll_blessing(row["args"], chapter["bless_pool"], held, rng)]
    elif row["type"] == data.SHOP:
        for item in data.TABLE["shop"][str(row["args"][0])]:
            if item["award_type"] == data.SHOP_BLESSING:
                weights = data.TILES[item["award_param"]]["args"]
                tile["args"] += [item["id"], roll_blessing(weights, chapter["bless_pool"], held, rng)]
    return tile


# The layout of a chapter's floor; floors past the last layout repeat it.
def layout(chapter_id: int, floor: int) -> dict:
    layouts = data.TABLE["floors"][str(data.CHAPTERS[chapter_id]["group_id"])]
    return layouts[str(min(floor, max(int(key) for key in layouts)))]


# How many monsters a floor's layout allows (on the list of unused things).
def monster_total(chapter_id: int, floor: int) -> int:
    return layout(chapter_id, floor)["monster_limit"]


# Whether a tile type may go in the cell at `index`.
def _column_allows(tile_id: int, index: int) -> bool:
    column = (index - 1) % data.COLS + 1
    kind = tile_type(tile_id)
    if kind == data.ENTRANCE:
        return column <= data.ENTRANCE_COLUMNS
    if kind == data.EXIT:
        return column >= data.COLS - data.ENTRANCE_COLUMNS + 1
    return True


# Whether the cell at `index` touches a placed entrance, which battles avoid.
def _near_entrance(cells: dict, index: int) -> bool:
    row, column = divmod(index - 1, data.COLS)
    return any(abs(row - (other - 1) // data.COLS) <= 1 and abs(column - (other - 1) % data.COLS) <= 1
               for other, tile_id in cells.items() if tile_id and tile_type(tile_id) == data.ENTRANCE)


# Puts the layout's random tiles into free cells: entrances first, then exits, then the rest.
# A tile goes in the first shuffled free cell its type allows, keeping battles away from the entrance when possible.
def _scatter(cells: dict, free: list, random_tiles: list) -> None:
    order = sorted(random_tiles, key=lambda tile: {data.ENTRANCE: 0, data.EXIT: 1}.get(tile_type(tile[0]), 2))
    for tile_id, count in order:
        for _copy in range(count):
            fighting = tile_type(tile_id) in data.BATTLE_TILES
            pick = next((index for index in free if _column_allows(tile_id, index)
                         and not (fighting and _near_entrance(cells, index))), None)
            if pick is None:
                pick = (next((index for index in free if _column_allows(tile_id, index)), None)
                        or (free[0] if free else None))
            if pick is None:
                break
            free.remove(pick)
            cells[pick] = tile_id


# A new floor's tiles in reading order, with only the entrance shown.
def build(chapter_id: int, floor: int, held: list, rng: random.Random = None) -> list:
    rng = rng or random.Random()
    chapter, plan = data.CHAPTERS[chapter_id], layout(chapter_id, floor)
    cells = {index: 0 for index in range(1, data.ROWS * data.COLS + 1)}
    for row, column, tile_id in plan["fixed"]:
        cells[(row - 1) * data.COLS + column] = tile_id
    free = [index for index in cells if not cells[index]]
    rng.shuffle(free)
    _scatter(cells, free, plan["random"])
    if not any(tile_type(tile_id) == data.ENTRANCE for tile_id in cells.values() if tile_id):
        pick = next((index for index in free if (index - 1) % data.COLS + 1 <= data.ENTRANCE_COLUMNS), free[0])
        cells[pick] = data.ENTRANCE_TILE
    tiles = [new_tile(index, cells[index], chapter, held, rng) for index in sorted(cells)]
    for tile in tiles:
        if tile_type(tile["grid_id"]) == data.ENTRANCE:
            tile["state"] = data.SHOWN
    return tiles
