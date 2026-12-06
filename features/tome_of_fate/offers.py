# What a Tome of Fate run offers: phrases, tasks, rest options and weighted picks.
# Picks use hash() of numbers only, which is the same in every run of the server, so logging in again shows the same offer.

from typing import Optional

from features.tome_of_fate import fight_data as data


# The Lost Value change an event option's text states, negative to lower it, or None if it states none.
def lost_value_change(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    found = data.LOST_VALUE_BY.search(text)
    if found:
        amount = int(found.group(2))
        return -amount if found.group(1).lower() == "reduce" else amount
    found = data.LOST_VALUE_GAIN.search(text)
    if found:
        return int(found.group(1))
    found = data.LOST_VALUE_SIGNED.search(text)
    if found:
        amount = int(found.group(2))
        return -amount if found.group(1) == "-" else amount
    return None


# One of `entries`, picked by the weight at `weight_index` using the numbers in `seed`.
# Entries with no weight are never picked; None if none has weight.
def weighted_pick(entries: list, weight_index: int, seed):
    weighted = [entry for entry in entries if int(entry[weight_index]) > 0]
    if not weighted:
        return None
    roll = hash(seed) % sum(int(entry[weight_index]) for entry in weighted)
    for entry in weighted:
        if roll < int(entry[weight_index]):
            return entry
        roll -= int(entry[weight_index])
    return weighted[-1]


# The owned phrases (id -> grade) still below their top grade, ordered by id.
# The order matters: the game answers with a position in this list.
def upgradable_phrases(owned: dict) -> list:
    return [phrase for phrase in sorted(owned)
            if owned[phrase] < (data.PHRASES.get(phrase) or {}).get("MaxGrade", owned[phrase])]


# The options a rest card shows at `step` (from 1); the table's empty places are left out.
def rest_options(group: int, step: int) -> list:
    steps = data.RECUPERATION_GROUPS.get(group) or []
    if not 1 <= step <= len(steps):
        return []
    return [option for option in steps[step - 1].get("Recuperation") or [] if option]


# `count` different tasks from a task group, picked with `seed_key`.
def task_offer(group: int, count: int, seed_key: tuple) -> list:
    remaining = list(data.TASK_GROUPS.get(group) or [])
    if not remaining or count <= 0:
        return []
    return [remaining.pop(hash((seed_key, pick)) % len(remaining)) for pick in range(min(count, len(remaining)))]


# The game's task condition types and the run counter each one watches.
# A condition's parameters name the item or card type for some.
def _counter_of(kind: int, parameters: list) -> Optional[str]:
    if kind == 100002:
        return "room_pass"
    if kind == 100006:
        return f"get_item:{parameters[1]}"
    if kind == 100010:
        return "monster_died"
    if kind == 100011:
        return f"open_card:{parameters[0]}"
    if kind == 100012 and parameters[0] == 1:
        return "ornament_gain"
    if kind == 100013:
        return "lost_value_deleted"
    if kind == 100014:
        return "room_pass_no_damage"
    return None


# The run counter a task watches and the number it needs: (None, 0) without a condition.
# The counter is None for conditions the server cannot count.
def task_goal(task: dict) -> tuple:
    condition = data.TASK_CONDITIONS.get(int((task.get("Condition") or [0])[0] or 0))
    if not condition:
        return None, 0
    kind, parameters = condition["type"], condition["param"]
    override = data.TASK_COUNTER_OVERRIDES.get(int(task.get("Id") or 0))
    counter = override if override is not None else _counter_of(kind, parameters)
    return counter, int(condition["value"])


# The weight of each school in a pool, with the starting school boosted and extra weight from ornaments.
# Only schools the pool already has can gain weight.
def _school_weights(pool: dict, school: Optional[int], boost: int, school_bonus: Optional[dict]) -> dict:
    weights = {int(sect): int(weight) for sect, weight in pool.get("SectWeigh") or []}
    if school is not None and int(school) in weights:
        weights[int(school)] *= boost
    for sect, bonus in (school_bonus or {}).items():
        if sect in weights:
            weights[sect] += bonus
    return weights


# The grade a phrase is offered at: its quality, upgraded by one when the position's chance (0 to 1) comes up.
def _offered_grade(phrase: int, quality: int, position: int, upgrade_chance, seed_key: tuple) -> int:
    top = data.PHRASES[phrase].get("MaxGrade", quality)
    grade = min(quality, top)
    chances = upgrade_chance if isinstance(upgrade_chance, (list, tuple)) else []
    chance = chances[position] if position < len(chances) else 0.0
    if chance > 0 and (hash((seed_key, "up", position)) % 10000) < chance * 10000:
        grade = min(grade + 1, data.PHRASES[phrase].get("MaxGrade", grade + 1))
    return grade


# The phrases a drop pool offers, as {"id", "grade"} rows, without any already owned.
# The pool's size can be changed by ornaments (`count_change`), but one is always offered if any can be.
# Each is weighted by its school's weight times its quality's weight; the game's exact weighting is unknown.
# `upgrade_chance` lists each position's chance of arriving one grade higher.
def phrase_offer(drop: int, seed_key: tuple, owned: dict, school: Optional[int] = None, boost: int = 1, count_change: int = 0,
                 upgrade_chance: float = 0.0, school_bonus: Optional[dict] = None) -> list:
    pool = data.PHRASE_DROPS.get(drop)
    if not pool:
        return []
    schools = _school_weights(pool, school, boost, school_bonus)
    qualities = {int(quality): int(weight) for quality, weight in pool.get("QualityWeigh") or []}
    candidates = []    # (phrase, quality, weight), in id order so a seed always picks the same
    for phrase, row in data.PHRASES.items():
        if phrase in owned:
            continue
        weight = schools.get(row.get("Sect"), 0) * qualities.get(row.get("Quality"), 0)
        if weight > 0:
            candidates.append((phrase, row.get("Quality"), weight))
    candidates.sort()
    offer = []
    size = max(1, int(pool.get("ChooseCnt") or 1) + count_change)
    for position in range(min(size, len(candidates))):
        roll = hash((seed_key, position)) % sum(weight for _phrase, _quality, weight in candidates)
        reached = 0
        for index, (phrase, quality, weight) in enumerate(candidates):
            reached += weight
            if roll < reached:
                offer.append({"id": phrase,
                              "grade": _offered_grade(phrase, quality, position, upgrade_chance, seed_key)})
                candidates.pop(index)
                break
    return offer
