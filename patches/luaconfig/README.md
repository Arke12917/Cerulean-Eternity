# The luaconfig patches

Each `.luapatch` file here is one step of the changes this project makes to the game's `luaconfig` pack: the game's data tables (`XLS/...`: characters, skills, stages, text keys, guides, shops). They are applied to **your own copy** of the game. The format and the tools are described in `patching/README.md`; the order and the way the files are made are the same as in `patches/lua/README.md`.

## Apply

```
python -m patching.cli apply --pack <your luaconfig .ab> --key <its key> --target global --pack-name luaconfig --patches patches/luaconfig --out luaconfig_patched.ab
```

`--target` is `global`, `cn` or `ios`. A block that names `targets:` is applied only to those clients.

## What is in these files

- Most of them add, change or remove rows of one table. Many chunks of this pack were built without debug information, so their hunks read like `L4_1 = ...` (blocks marked `strip-names`). The files are big, because a table is a long list of rows.
- A file can add a whole table (`new-chunk`).
- **The two asset index chunks are rows, not source:** `BundleRef/bundle_deps.lua` and `BundleRef/assettobundle.lua` map every asset to the bundle that holds it, and what a build changes in them is a few thousand rows out of tens of thousands. As source edits it would be hundreds of thousands of lines, so each client has a file of rows instead: `asset_index_global.luaindex`, `asset_index_cn.luaindex`, `asset_index_ios.luaindex` (`-` the row as it is, `+` the row it gets). `apply` applies it after the edit files. To make one for your own build: `python -m patching.cli index-make --pack <original luaconfig> --other <your luaconfig> --key <key> --out asset_index_<client>.luaindex`. See `patching/asset_index.py`.

## What has been checked

The files were applied to the original `luaconfig` pack of each client and the result was compared chunk by chunk with the pack the server ships (`python -m patching.cli compare`):

| client | byte for byte | same instructions | same decompiled source | equal values when run | different |
|---|---|---|---|---|---|
| Global Android | 4681 | 197 | 1 | 19 | 0 |
| CN Android | 4927 | 74 | 1 | 28 | 0 |
| hybrid iOS | 4681 | 197 | 1 | 19 | 0 |

No chunk is different, and none is in one pack only. A chunk of the "equal values" column (the two asset index chunks are among them) is a data table whose instructions differ from the game's, because it was built without debug information and its decompile is written step by step. Both are run by a Lua 5.4 interpreter and the tables they return are compared key by key, so the content is the same (the language manager, which some tables call while they load, is replaced by a stand-in that answers with the call's own text).
