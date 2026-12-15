# Building the game data from your own client

The server reads about 300 data files from `gate/` (`gate/data/`, and six tables next to it). They are the game's own config, so they are not in this repository.
This folder makes them from the client files you already have.

## What you need

- The Global client's files as the installer writes them (the folder of hashed `.ab` bundles, with the patched files), because the data must match the client you play on.
- The key of the game's Lua packs: the client's `.apk` / `.xapk`, or a file with the 256 key bytes. `installer/luakey.py` explains where the key is found.
- Python 3 with `UnityPy` (`pip install -r installer/requirements.txt`) and a Lua 5.4 interpreter (`lua5.4`, `lua54` or `lua` on the path, or set `BEACON_LUA`).
- Optional, but needed for the data of a backported character that the Global client only has as a placeholder: the CN client's files (`--cn-assets`). They give the retrieval (gacha) banners of Balalaika and the real advance coefficients of her row in `combat_effectiveness/advance_coeff.json` (without them that row stays 1).

## Running it

```
python tools/gamedata/build.py extract <assets folder> <key file | apk | xapk> <working folder> [--cn-assets <CN assets folder>]
python tools/gamedata/build.py build <working folder>
```

`extract` writes the client's config tables to the working folder (about 5,000 luaconfig chunks and a few hundred raw tables; it takes a few minutes).
`build` runs every builder and writes the data files into `gate/`. `--only <builder> ...` runs some of them, and `--gate <folder>` writes somewhere else.

## Checking what is covered

```
python tools/gamedata/build.py status          # the files that have a builder
python tools/gamedata/build.py status --all    # every file the server needs, and `-` for the ones without a builder yet
python tools/gamedata/build.py verify <built gate folder> <another gate folder>
```

`expected_files.txt` lists every file a working server reads (names only). `verify` compares two sets by value, so line endings, key order and a top-level `_comment` do not matter. For a file that differs it lists the first three differences and says how many there are in all and in how many entries (`[324 differences in all, in 18 entries]`), so a long list of changes is not mistaken for one.

## How the builders work

- `clientconfig.py` reads the client's two config bundles: `luaconfig` (a Lua pack, each chunk one table as Lua 5.4 bytecode) and the raw config bundle (plain Lua table text).
- `lua/` holds the builders written in Lua. They run the chunks the way the game does and print JSON.
- `builders/` holds the builders written in Python. They read the tables through `builders/configtree.py`.
- `build.py` lists the builders (`LUA_BUILDERS`, `PY_BUILDERS`) and runs them. A builder that needs another builder's file runs after it (the side-story builder reads the experience tasks).

## Where it stands

All 298 files the server reads are covered, so a build gives a complete `gate/` (a smoke test that imports the gate and fight servers over a fresh build prints no warning). `status` names the source of each:

- 246 are built from the client's config. 101 of them are the room scene scripts (`builders/scene_raw.py`); the other 145 come from the builders: `builders/recipes.json` for plain table readings, and the small readers in `mixed.py`, `activities.py`, `catalogs.py`, `building.py`, `tome.py`, `puzzle.py`, `skills.py`, `hubjourney.py`, `chapters.py` and `roomevents.py` (each lists its files in a `FILES` table). 22 of the 246 also take an overlay (below), which adds the hand-written fields.
- 52 are written by hand and shipped in `authored/`: the 50 tables under `gate/data/tables/`, `data/routine_activity_ids.json` (which of the client's activities this server opens: a choice, with the reasons written in the file) and `data/notices.json` (the server notice list, empty at the start and edited while the server runs).

One input is a hand-made list: `chapter_event_rooms.json` names the rooms whose scene events the three chapter room event files list (the client's tables do not say which of a chapter's rooms the server plays).

A clean build (with the CN client's config extracted too, see `extract --cn-assets`) was compared with the files of a working server: 256 are identical by value and 41 differ. `verify` accepts three differences that do not change what the server reads: an empty list against an empty object, a `FinishiConditionDict` written as a padded list against an object, and decimal numbers that agree to 1e-5. The 41 that differ, and what is known about each:

The client's tables are newer than the working server's copy, so the built file has more:

- `assist_pool.json`, `point_reborn.json` and `chapter_settle_room_node_map.json` have rows of chapter 8 (stages such as 10080100) that the working server's copy lacks.
- `weapon_data.json` has the three weapons of character 1001028 (2010280 to 2010282); `fixed_buddy.json` has ten rows (two backported characters and test rows); `guide_fight_ui.json` has eighteen guides; `item_stack_sizes.json` has a few more items; `chapter_team.json` has two stages (10032501 and 10033001) and one empty `StandbyId` the working server's copy writes as `[]`.
- `buddy_voice_ids.json`, `buddy_voice_favor_gates.json` and `buddy_equip_progression_costs.json` have the rows of characters 1001028 to 1001030 (and 1001030's last voice id differs).
- `energy_magics.json` differs in 41 values, all of Balalaika's skills 102513 to 102571 (for example 0.4 against 0.35 for 102513011, 0.8 against 0.35 for 102521011): the client's values are those of her reworked kit and the working server's copy has the old ones. It also has 73 magics that copy lacks (Zhantan's, and one of Balalaika's). `skill_levels.json` names other materials for the 18 skills of Balalaika (102501 to 102506: 1089 to 1091 here, 1086 to 1088 there), Black Florence (102901 to 102906: 1089 to 1091 here, 1080 to 1082 there) and Zhantan (103001 to 103006: 1086 to 1088 here, 1083 to 1085 there), and nothing else differs in that file. The game's client shows the materials of this build, so a server that charges the working server's copy refuses a Florence upgrade (the player has the item the screen shows, not the one the server asks for); use the built file. `buddy_data.json` in `visible` and `release_time` for Black Florence and Zhantan (the client lists them as visible now, the working server's copy has them hidden; the roster loader takes both either way because they are in `BACKPORTED`, so nothing changes).
- `combat_effectiveness/attr_tables.json` differs for character 1001030: the working server's copy holds the values of 1001001 (a placeholder from before the client had her rows), the client has her own. The names `elmeftadd1` and `max_hp` are not in the client's `attribute_define`; they are listed in `builders/attr_tables.py` (`EXTRA_ATTRIBUTE_NAMES`).
- `combat_effectiveness/advance_coeff.json` is identical now. The Global table has only the placeholder 1 at every step for Balalaika (1001025) and the CN client's table has her real values (88.8 to 142.1), which is what the working server's copy holds; the builder (`advance_coeff` in `builders/mixed.py`) takes the CN row for a character whose Global row is only placeholders. Without the CN config (`extract` without `--cn-assets`) her row stays 1, so extract it too.
- `retrieval.json`: Black Florence's banners (pools 1008 and 129) are pools of the client but their drop layers, guarantees and leaves are in neither the Global nor the CN client's drop tables; they are hand-written and now live in `overlays/data/retrieval.json` (13 rows: leaves 4000029 and 4100290 to 4100292, layers 1008, 129, 1000014, 1001291, 1010080, 1010081, guarantees 1008, 1010080, 129), so the build has them. What still differs is four pools (54001, 54002, 59001, 59002) that the client has and the working server's copy lacks; the server offers only the pools in `ACTIVE_POOLS`, and these are not in it.

- `achievements.json` is identical because of an override (`overlays/data/achievements.json`): the client's condition for the chapter 8 clear achievement 1065 names node 800015 (8-15, the last node of chapter 8 in the CN build the row came from), the server uses 800019 (8-19, the last node here), and the client reads that number as display text only. Without the override the achievement would be earned at 8-15.
- `room_events/raw/Sc0102.10120204`, `10120502` and `10120505` are the chapter 1 room scripts of the lessons patch (bug batch of 2026-12-11, raw bundle `5d591fc0`): the client's scripts now have Ninsar's and Enki's joins and Nanna's and Enki's lessons, the working server's copy has the older scripts. `Sc0203.102304` to `102309` of the working server's copy carry extra `room_id`, `scene_logic_id` and `source` fields the server does not read, and for rooms 102307 and 102308 the working server's copy is a hand-made summary (`functional_npc`, `story_id_list`, `monster`, `timeline`) instead of the client's script, which the built files hold. Nothing in the server reads those summary fields; the built scripts are what the client runs, so those two rooms now run their real events. This is the one place where a deploy changes behaviour that has not been tried on a device.

The built file carries more fields than the working server's copy, and the server reads the fields it knows and defaults the rest:

- `exchange_shop_1004/1005/1007_goods.json` have more fields per row (`condition`, `quota`, `reset_type`); `guide_fight_ui.json` has `complete_step` 1, 2 or 3 where the working server's copy has 0 for 450 guides (that copy was dumped from a running client and may hold a progress value).
- `chapter2_nodes.json` and `chapter3_nodes.json` have fields the other lacks (`ex_point_id`, `ex_chapter_id`, `ex_chapter_unlock_condition`, `hard_chapter_id` in chapter 2; `row` and `column` of the maps of chapter 3 and of floor 3 of chapter 2; `next` on the story nodes of chapter 3). The unlock texts and the notes on where each map came from are in their overlays.
- `room_events/chapter1_map_connect.json` marks two more connections of floor 1013 with the `unlock_condition` the client's table has (the server does not read it).

Only the order or the wording differs:

- `vulcans_grace.json` lists its weapon pool and its two special weapons in another order (the server only checks that a weapon is in the pool); `story_recap_ids.json` lists the chapter 8 videos after group 108, where the working server's copy puts them last; `scene_journey_events.json` lists the actions of some steps (event 4 steps 3, 14 and 16; event 7 steps 1 and 8) in the client table's row order where the working server's copy has another order, and keeps a parameter the client's table leaves out as `null` in its place (the working server's copy did for three steps of event 4, the builder now does too; before, the later parameters shifted by one). The server reads only the `events` of this file, never the `steps`.
- `barbecue_stall_tasks.json` and `building_tasks.json` use the client's own task text where the working server's copy has shorter names written by hand; `ch2_choose_npc.json` has the client's label for the first option of NPC 102011 (the server reads only the results); `room_events/chapter{1,2,3}_battle_tasks.json` have the client's own task text (in Chinese, or the English a language key resolves to) where the working server's copy has hand translations (the server sends task ids, not the text).
- `room_events/chapter2_room_events.json`: one chest (room 1211) has no `custom_event_name` where the working server's copy has an empty one.

The scene files differ in four places:

- `Sc0102.10120204`, `10120502` and `10120505` differ in their actions: the working server's copy comes from another version of the scene.
- `Sc0203.102304` to `102309`: four have three extra keys (`room_id`, `scene_logic_id`, `source`) that an older tool added, and `102307` and `102308` in the working server's copy hold other data than the client's scene table.

The room event files of chapters 2 and 3 list only the chests a room places when it is entered; chapter 1's lists every chest action of the scene (`roomevents.py` says why: the server's chapter 1 code reads them that way). The wave counts (`expected_wave_kills`) are the sum of the monster waves the room's monster events add; chapter 1's file has none because its code does not read one.

## Overlays: the hand-written part of a file

Some files are mostly read from the client but carry a few fields that only a person can write: a label, a note, a translation of a name the game never shows. Those fields live apart, in `overlays/<path of the file below gate/>`, and `build` adds them to the built file after the builders have run (`build.py status` shows such a file as `<builder>+overlay`).

An overlay file is JSON:

- `_comment`: what it adds and why the client cannot give it.
- `match`: for each list of rows in the file (`"tasks"`), the field that tells the rows apart (`"id"`).
- `add`: the fields to add, written in the shape of the file. Objects are merged key by key, rows of a list are merged through the `match` field.

An overlay never changes a value the builder made: if it repeats a built value it must be equal, and a row that no built row matches stops the build. So the client's data stays the source of every number, and a stale overlay shows up at once. To write an overlay for a file that was made by hand, build the derived part first, then run `python build.py overlay <built gate> <gate with the hand-made file> <file> --match tasks=id --comment "..."`; it writes `overlays/<file>` with only the fields the built file lacks. `tests/test_gamedata_overlay.py` covers the merge.

An overlay may also carry an `override`: `{"reason": ..., "set": {...}}`, the few values written over what the builder made (in the same shape as `add`). The reason is required and says what in the server needs the value to differ from the client's (the one use so far is the target of newbie task 22306 in `newbie_task_conditions.json`). `overlay.replace` applies it.

The overlay files are in `overlays/` (22 at the moment): the activity, task and catalog files with labels or notes, the chapter node files (unlock texts and map notes), the chapter 1 maze rooms the server added to the client's maps (`room_events/chapter1_map_connect.json`), the task each node starts on (`room_events/chapter{1,2,3}_battle_tasks.json`) and the wave split of room 1311.

## Adding a builder

1. Add a recipe to `builders/recipes.json` if the file is a plain reading of a table; otherwise write `lua/gen_<name>.lua` (prints JSON, or writes the file it is given) or `builders/<name>.py` (reads through `configtree`, writes below `configtree.ROOT/gate/`). A file that is not in the client at all (written by hand) goes under `authored/`, laid out like `gate/`.
2. Add it to `LUA_BUILDERS` or `PY_BUILDERS` in `build.py`, with the files it makes (relative to `gate/`).
3. Run `build`, then `verify` against a working server's `gate/` folder. A file that differs needs a reason, written down here.
