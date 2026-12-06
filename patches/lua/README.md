# The client Lua patches

Each `.luapatch` file here is one step of the changes this project makes to the game's own Lua code (the `luagame` pack): what it does, why, and the lines it changes. They hold only the changed lines and a few lines around them, and are applied to **your own copy** of the game. The format and the tools are described in `patching/README.md`.

## Order

The files are applied in the order of their numbers (one order for all three clients; a block that names `targets:` is applied only to those), and each one is written against the code the files before it left behind. The numbers are the order the changes were built in, not the numbers of the project's own patch record. A file's title and first comment line name the record entry it belongs to (`Patch record #83`). Where an entry took several builds, the later builds say that they continue the first.

The first file for a chunk is the whole difference between the game's own chunk and the one the server ships after the early work, so it can contain changes that the record lists as separate patches, or later changes to the same chunk. From the backup chain onward every file is one build.

## Apply

```
python -m patching.cli apply --pack <your luagame .ab> --key <its key> --target global --patches patches/lua --out luagame_patched.ab
```

Only the functions a patch changes are replaced. Every other function of a chunk keeps the game's own bytes, because a decompile does not always read a function the way the game's compiler wrote it.

## What has been checked

The files were applied to the original `luagame` pack of each client, and the result was compared chunk by chunk with the pack the server ships (`python -m patching.cli compare`):

| client (original pack) | byte for byte the same | same instructions (only names, line numbers or the recorded source name differ) | other instructions, same decompiled source | different |
|---|---|---|---|---|
| Global Android | 1314 | 247 | 1 | 7 |
| CN Android | 1433 | 135 | 1 | 7 |
| hybrid iOS (Global content on the CN app) | 1312 | 249 | 1 | 7 |

Checked again from a fresh clone of this repository (the same numbers). The one chunk with other instructions but the same decompiled source is `uimodule/monthtask/ui_monthtask.lua`; the seven that differ are the rest of the list below. No chunk is in one pack only. The chunks that differ are the same few in all three clients:

- `gamelogic/activity/time_limited_activity_mgr.lua`, `ui/uiobject.lua`, `uimodule/character/char_enter_view.lua`, `uimodule/character/screen_buddy_tips.lua`, `uimodule/monthtask/ui_monthtask.lua`, `uimodule/stage_activity/online_battle/online_team.lua`, `uimodule/uimain/signboard_girl_change.lua`, and `uimodule/player/player_new.lua` (Global and iOS) or `uimodule/player/player_new_spine_change.lua` (CN).
- In each, a function a patch changed is laid out with different jumps than the shipped one: the game's compiler writes `a or b and c or d` and similar expressions with a different jump layout than the `luac` used here. The decompile of the changed function says the same thing as the shipped one, but the instruction lists are not equal, so it has not been proven equal.

`decompiler_fixes.luafix` repairs the one place where `unluac` writes Lua that does not compile (`uimodule/player/player_new.lua`); see `patching/README.md`.

The three clients' own build histories were replayed to get these files, so a file's blocks are written for the clients that have it: where the code of two clients differs, the same change is two blocks, one for each. The hybrid iOS rendering experiments of November 2026 (about 25 builds that ended in one patch, the dark-gradient guard) are one file.

## The other patches

The other two Lua packs and the rest of the client are in their own folders: `patches/luaconfig/`, `patches/luabehavior/`, `patches/dll/`, `patches/assetbundle/`, `patches/native/`, `patches/smali/`, `patches/apk/` and `patches/ios/` (each has a README).
