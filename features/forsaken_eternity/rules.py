# What counts in the puzzle game, the music game and the Möbius stages, and the event's tasks.
# `state` below is the account's saved progress in the event.

import os

import clock
import gamedata
import state_store

# The event's tables, copied from the game's own data.
DATA = gamedata.read_json(os.path.join(gamedata.DATA_DIR, "forsaken_eternity.json"))
# The three parts, each under its activity number in the file.
# The puzzle game.
PUZZLE = DATA["puzzle"]["29"]
# The music game.
MUSIC = DATA["music"]["30"]
# The Möbius stages.
MOBIUS = DATA["mobius"]["23"]
# The activity numbers the game puts in each part's messages.
PUZZLE_ID, MUSIC_ID, MOBIUS_ID = PUZZLE["activity_id"], MUSIC["activity_id"], MOBIUS["activity_id"]
# The three activity numbers together, for the event menu.
ACTIVITY_IDS = (MOBIUS_ID, PUZZLE_ID, MUSIC_ID)

# Puzzle levels by id.
PUZZLE_EPISODES = {episode["id"]: episode for episode in PUZZLE["episodes"]}
# Möbius stages by stage id.
MOBIUS_EPISODES = {episode["id"]: episode for episode in MOBIUS["episodes"]}
# The same stages by the battle id ("epi_id") that a battle reports.
MOBIUS_BY_EPI = {episode["epi_id"]: episode for episode in MOBIUS["episodes"]}
# The stage type of Möbius stages in the game's list. Nothing reads it (on the list of unused things).
CHALLENGE_TYPE_MOBIUS = 19
# Songs by id.
MUSIC_EPISODES = {episode["id"]: episode for episode in MUSIC["episodes"]}
# Song chapters by id: each lists its songs.
MUSIC_CHAPTERS = {chapter["id"]: chapter for chapter in MUSIC["chapters"]}
# Every task of the event by id: both puzzle and music parts and the Möbius stages.
TASKS = {task["id"]: task for task in PUZZLE["tasks"] + MUSIC["tasks"] + MUSIC["hard_tasks"] + MOBIUS["tasks"]}

# Puzzle grades, the game's PUZZLE_GAME_SCORE_GRADE list: no grade yet, A, and S for a fast clear.
GRADE_UNKNOWN, GRADE_A, GRADE_S = 0, 1, 2
# "Not cleared" as a puzzle clear time: the game counts a level cleared when its time is above 0.
NOT_CLEARED = -1
# When the puzzle game opened; each level opens a number of days later.
PUZZLE_OPEN_TIME = PUZZLE["open_time"]
# How many star goals a Möbius stage has.
STARS_PER_STAGE = 3

# What the event's tasks count, as numbered in the game's task table.
COND_EPISODE_PASSED = 1024       # a given Möbius stage cleared
COND_MOBIUS_STARS = 1177         # stars earned over all Möbius stages
COND_PUZZLE_PASS = 1179          # puzzle levels cleared
COND_PUZZLE_S = 1180             # puzzle levels with grade S
COND_MUSIC_SCORE = 1181          # total score over all songs
COND_MUSIC_STAR = 1182           # stars on a given song
COND_MUSIC_COUNT = 1183          # songs with at least one star
COND_MUSIC_COMBO = 1184          # the best combo on any song


# The account's saved event progress, with every part present.
def load(account_id: str) -> dict:
    saved = state_store.load_profile(account_id).get("forsaken") or {}
    return {
        "puzzle": dict(saved.get("puzzle") or {}),                    # level id -> clear time and grade
        "music": dict(saved.get("music") or {}),                      # song id -> best score, stars, combo, seen
        "music_score_total": int(saved.get("music_score_total", 0)),  # every score added up, for a task
        "mobius": dict(saved.get("mobius") or {}),                    # stage id -> stars earned
        "claimed": list(saved.get("claimed") or []),                  # claimed task ids
    }


# Saves the event progress.
def save(account_id: str, state: dict) -> None:
    state_store.update_profile(account_id, forsaken=state)


# The saved clear time of a puzzle level.
def _clear_time(state: dict, level_id: int) -> int:
    return int((state["puzzle"].get(str(level_id)) or {}).get("pass_second", NOT_CLEARED))


# One puzzle level as the game receives it.
def puzzle_entry(state: dict, level_id: int) -> dict:
    record = state["puzzle"].get(str(level_id)) or {}
    opens = PUZZLE_OPEN_TIME + int(PUZZLE_EPISODES[level_id]["open_day"]) * 86400
    return {"id": level_id, "pass_second": _clear_time(state, level_id), "start_time": opens,
            "grade": int(record.get("grade", GRADE_UNKNOWN))}


# Every puzzle level, in the game's order.
def puzzle_list(state: dict) -> list:
    return [puzzle_entry(state, level_id) for level_id in sorted(PUZZLE_EPISODES, key=lambda i: PUZZLE_EPISODES[i]["sort"])]


# Records a puzzle clear, keeping the best time and grade.
# False (nothing saved) for an unknown level, a time over the limit, or a previous level that is not cleared.
def puzzle_pass(state: dict, level_id: int, seconds: int) -> bool:
    level = PUZZLE_EPISODES.get(level_id)
    if level is None or seconds <= 0 or seconds > level["pass_time"]:
        return False
    if level["front"] and _clear_time(state, level["front"]) <= 0:
        return False
    record = state["puzzle"].setdefault(str(level_id), {"pass_second": NOT_CLEARED, "grade": GRADE_UNKNOWN})
    if record["pass_second"] <= 0 or seconds < record["pass_second"]:
        record["pass_second"] = int(seconds)
    grade = GRADE_S if seconds <= level["epic_pass_time"] else GRADE_A
    record["grade"] = max(int(record["grade"]), grade)
    return True


# Whether a song can be played: it has no previous song, or the previous one has a star.
def music_unlocked(state: dict, song_id: int) -> bool:
    previous = MUSIC_EPISODES[song_id]["front"]
    return not previous or int((state["music"].get(str(previous)) or {}).get("star", 0)) > 0


# One song as the game receives it; the "new" dot shows on open songs never looked at or played.
def music_entry(state: dict, song_id: int) -> dict:
    record = state["music"].get(str(song_id)) or {}
    is_new = bool(music_unlocked(state, song_id) and not record.get("read") and not record.get("score"))
    return {"episode_id": song_id, "score": int(record.get("score", 0)), "is_red": is_new, "star": int(record.get("star", 0)),
            "combo_num": int(record.get("combo", 0))}


# One song chapter as the game receives it, with only its open songs.
def music_chapter(state: dict, chapter_id: int) -> dict:
    songs = [music_entry(state, song_id) for song_id in MUSIC_CHAPTERS[chapter_id]["episodes"] if music_unlocked(state, song_id)]
    return {"id": chapter_id, "episodes": songs}


# Every song chapter, in the game's order.
def music_chapters(state: dict) -> list:
    return [music_chapter(state, chapter_id) for chapter_id in sorted(MUSIC_CHAPTERS, key=lambda c: MUSIC_CHAPTERS[c]["sort"])]


# Records a played song, keeping the best score and combo; stars are the score marks reached.
# Returns False (nothing saved) for a song that is unknown, not in the chapter or locked, or a negative score or combo.
def music_report(state: dict, chapter_id: int, song_id: int, score: int, combo: int) -> bool:
    chapter, song = MUSIC_CHAPTERS.get(chapter_id), MUSIC_EPISODES.get(song_id)
    if chapter is None or song is None or song_id not in chapter["episodes"] or not music_unlocked(state, song_id):
        return False
    if score < 0 or combo < 0:
        return False
    record = state["music"].setdefault(str(song_id), {"score": 0, "star": 0, "combo": 0, "read": True})
    record["score"] = max(int(record["score"]), int(score))
    record["combo"] = max(int(record["combo"]), int(combo))
    record["star"] = sum(1 for mark in song["star_score"] if record["score"] >= mark)
    record["read"] = True
    state["music_score_total"] += int(score)
    return True


# Marks a song as looked at, which removes its "new" dot. False if the song is not in the chapter.
def music_read(state: dict, chapter_id: int, song_id: int) -> bool:
    if song_id not in MUSIC_EPISODES or song_id not in (MUSIC_CHAPTERS.get(chapter_id) or {}).get("episodes", ()):
        return False
    state["music"].setdefault(str(song_id), {"score": 0, "star": 0, "combo": 0})["read"] = True
    return True


# The battle each Möbius stage starts, by battle id, in the form the server's stage table uses.
def mobius_routes() -> dict:
    return {episode["epi_id"]: dict(
        tower_id=episode["tower_id"], floor_id=episode["floor_id"], room_num=episode["room_num"], room_id=episode["room_id"],
        cur_tp_dir=0,    # entered from no particular door
        star_conditions=[dict(condition) for condition in episode["star_conditions"]], scene_logic=episode["scene_logic"],
        mobius_id=episode["id"]) for episode in MOBIUS["episodes"]}


# One Möbius stage as the game receives it: whether it has opened and the stars earned (one bit each).
def mobius_entry(state: dict, stage_id: int) -> dict:
    return {"id": stage_id, "time_open": MOBIUS_EPISODES[stage_id]["open_time"] <= clock.time(),
            "star_bit": int((state["mobius"].get(str(stage_id)) or {}).get("star_bit", 0))}


# Every Möbius stage.
def mobius_list(state: dict) -> list:
    return [mobius_entry(state, stage_id) for stage_id in sorted(MOBIUS_EPISODES)]


# Records a cleared Möbius battle, adding the stars in `mask` to those already earned. Returns the stage id.
def mobius_record(state: dict, battle_id: int, mask: int) -> int:
    episode = MOBIUS_BY_EPI[battle_id]
    record = state["mobius"].setdefault(str(episode["id"]), {"star_bit": 0, "passed": True})
    record["star_bit"] = int(record.get("star_bit", 0)) | int(mask)
    record["passed"] = True
    return episode["id"]


# (progress, whether complete) of one of the event's tasks.
# An unknown kind of task is an error, so that a new kind in the data cannot sit silently at zero.
def task_progress(state: dict, task: dict) -> tuple[int, bool]:
    kind, params, needed = task["type"], task["params"], task["value"]
    if kind == COND_PUZZLE_PASS:
        count = sum(1 for record in state["puzzle"].values() if int(record.get("pass_second", NOT_CLEARED)) > 0)
    elif kind == COND_PUZZLE_S:
        count = sum(1 for record in state["puzzle"].values() if int(record.get("grade", GRADE_UNKNOWN)) >= GRADE_S)
    elif kind == COND_MUSIC_SCORE:
        count = state["music_score_total"]
    elif kind == COND_MUSIC_STAR:
        count = int((state["music"].get(str(params[1])) or {}).get("star", 0))
    elif kind == COND_MUSIC_COUNT:
        count = sum(1 for record in state["music"].values() if int(record.get("star", 0)) > 0)
    elif kind == COND_MUSIC_COMBO:
        count = max([int(record.get("combo", 0)) for record in state["music"].values()] or [0])
    elif kind == COND_EPISODE_PASSED:
        stage_id = (MOBIUS_BY_EPI.get(params[0]) or {}).get("id")
        count = 1 if (state["mobius"].get(str(stage_id)) or {}).get("passed") else 0
    elif kind == COND_MOBIUS_STARS:
        count = sum(bin(int(record.get("star_bit", 0))).count("1") for record in state["mobius"].values())
    else:
        raise ValueError(f"unhandled Forsaken Eternity task condition type {kind} (task {task['id']})")
    return count, count >= needed
