# The luabehavior patches

Each `.luapatch` file here is one step of the changes this project makes to the game's `luabehavior` pack: the per-character, per-spell and per-scene behaviour scripts (`character/role/…`, `spell/equip/…`, `scene/daily/…`). They are applied to **your own copy** of the game. The format and the tools are described in `patching/README.md`, and the order and the way the files are made are the same as in `patches/lua/README.md`.

## Apply

```
python -m patching.cli apply --pack <your luabehavior .ab> --key <its key> --target global --pack-name luabehavior --patches patches/luabehavior --out luabehavior_patched.ab
```

`--target` is `global`, `cn` or `ios`. A block that names `targets:` is applied only to those clients.

## What is different from the luagame patches

- Some chunks of the served pack were built without debug information (`luac -s`), so their local variables have no names. The decompiler gives them its own names (`L4_3`) and writes every step of an expression on a line of its own. Their blocks say `strip-names`, and the hunks read that way. The changes are exact, but the code is not pleasant to read.
- A file can add a chunk (`new-chunk`): the new Zhantan tutorial scripts are added that way, with their whole source.
- `decompiler_fixes.luafix` repairs the one place where the decompiler writes a `goto` into a block, which Lua does not allow.

## What has been checked

The files were applied to the original `luabehavior` pack of each client and the result was compared chunk by chunk with the pack the server ships (`python -m patching.cli compare`):

| client | byte for byte the same | same instructions | different |
|---|---|---|---|
| Global Android | 2101 | 27 | 13 |
| CN Android | 2114 | 18 | 13 |
| hybrid iOS | 2101 | 27 | 13 |

No chunk is in one pack only. The 13 that differ are the same in all three clients, and all of them were built without debug information: `character/monster/20106401.lua`, `20106501.lua`, `character/role/1001004.lua`, `1001015_n.lua`, `1001016_new.lua`, `1001017_new.lua`, `1001020.lua`, `1001024.lua`, `1001025.lua`, `1001027.lua`, `1001029.lua`, `scene/daily/skill_teach/30/teach_zhantan_01.lua` and `spell/level/4032301.lua`. The decompile of such a chunk is written step by step, and the compile of that text has more instructions than the game's own, so the result is the same code written another way, and it has not been proven equal.
