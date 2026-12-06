# Making a client patch

The game's own code runs on the player's device, and a few of its rules had to change to work with this server: e.g. a screen that crashed, a menu that played the wrong music, a stage that needed a different squad. This folder holds the tools to change that code, to write each change down as a small readable file, and to apply those files to **your own copy** of the game. Nothing here contains the game: a patch file holds only the lines it changes and a few lines around them.

The game's Lua code lives in three packs: `luagame` (the screens and the game's logic), `luabehavior` (the scripts of fights and spells) and `luaconfig` (data tables). A pack is an encrypted bundle of chunks, one per Lua file, compiled to Lua 5.4 bytecode. These tools do `luagame`; the other two use the same steps and are added later.

## What you need

- **Your own game files**: the pack you want to change (a `luagame` `.ab` file from your install) and the pack's key. `installer/luakey.py` reads the key from your own APK or IPA: `python installer/luakey.py <your apk or ipa> <pack.ab> --out key.bin`.
- **Python 3 with UnityPy** (`pip install UnityPy`), the same as the installer.
- **Java**, **`unluac.jar`** and a **Lua 5.4 `luac`**. They are not shipped here. `unluac` turns bytecode back into source; `luac5.4` turns source into bytecode. Put `unluac.jar` in your home folder or set `BEACON_UNLUAC` to its path, and set `BEACON_LUAC` if your Lua 5.4 compiler is not called `luac5.4`, `luac54` or `luac`. The tools tell you which one is missing.

Run everything from the repository folder. Each command has `--help`.

## The four steps

**1. Read the chunk.** Say which client the pack is for (`global`, `cn` or `ios`: they have different packs) and which chunk you want. The output is the source of the chunk **as the patches already written leave it**, which is what your edit must be written against.

```
python -m patching.cli decompile --pack luagame.ab --key key.bin --target global --chunk gamelogic/chapter/chapter_mgr.lua > chapter_mgr.lua
```

**2. Edit the copy.** Change `chapter_mgr.lua` with any editor. Change only what you mean to: every other line is the game's.

**3. Write the patch.** The tool compares your copy with the source and writes the edit file, with as many unchanged lines around each change as it needs to find it in exactly one place.

```
python -m patching.cli make --pack luagame.ab --key key.bin --target global --chunk gamelogic/chapter/chapter_mgr.lua \
    --edited chapter_mgr.lua --number 143 --title "node-aware lineup lookup" --out patches/lua/143_node_lineup.luapatch
```

Open the file and write the comment at the top: **what** the patch does, **why**, and the **root cause**. A reader should not need anything else to judge it. Then set `targets:` to the clients it applies to; the tool only fills in the one you gave. The number is the patch's place in the order: patches are applied by number, and each is written against the result of the ones before it.

**4. Apply and check.** This applies every edit file in the folder to the pack, in order, and writes a new pack.

```
python -m patching.cli apply --pack luagame.ab --key key.bin --target global --patches patches/lua --out luagame_patched.ab
patch  143  gamelogic/chapter/chapter_mgr.lua  1 hunk(s), 1 of 209 functions changed, md5 66CDC35A...
```

"1 of 209 functions changed" is the isolation check. For each step the tool compiles the source with and without your edit and compares the instruction listings of every function, so it shows what your edit touched. If a patch you meant to be small changes many functions, look at why. If it says functions were added or removed, positions shifted and the count is only a hint.

The patched pack is a normal game file. To get it to players it goes into the server's files and the installer data (`resource-server/` and `installer/devtools/`, see `installer/README.md`).

## The edit file

```
# What the patch does, why, and the root cause.
patch: 143
title: node-aware lineup lookup
targets: global cn ios
chunk: gamelogic/chapter/chapter_mgr.lua
@@ M:get_chapter_team_config
   if node_id and not floor_num then
     floor_num = self:get_floor_num(point_id, node_id)
   end
+  if node_id then
+    local node_cfg = ShareRes.get_chapter_team_cfg(point_id, 1000 + node_id)
+    if node_cfg then
+      return node_cfg
+    end
+  end
   return ShareRes.get_chapter_team_cfg(point_id, floor_num)
 end
```

- Lines starting with `#` are the comment. `patch:`, `title:`, `pack:` (default `luagame`) and `targets:` come first; `chunk:` starts the edits of one chunk, and a patch may have several.
- A line after `@@` starts a hunk. Its lines start with a space (unchanged), `-` (removed) or `+` (added); the text after `@@` is only a label.
- A hunk is **found by its text, never by a line number**. It must match in exactly one place, so the same hunk fits the packs of all three clients even when their line numbers differ. If the source is not the one the patch was written against, applying fails and says which patch and chunk.
- A `targets:` line inside a chunk block narrows that block to some clients.

## The other kinds of edit files

The same tool writes and applies the edit files of the rest of the client. Each kind has its own ending and its own pair of commands (`--help` on a command lists its options), and the README of the folder under `patches/` says what is in it and how it was checked.

| kind | ending | what it changes | commands | folder |
|---|---|---|---|---|
| Lua source | `.luapatch` | a chunk of a Lua pack (shown above) | `decompile`, `make`, `apply`, `compare` | `patches/lua`, `patches/luaconfig`, `patches/luabehavior` |
| asset index rows | `.luaindex` | the rows of the two asset index chunks, which are data and not source | `index-make`, then `apply` | `patches/luaconfig` |
| AssetBundle objects | `.abpatch` | the fields of objects in a bundle, and whole text tables (from your own CN copy as `--donor`) | `bundle-make`, `bundle-apply`, `bundle-compare` | `patches/assetbundle` |
| native libraries | `.nativepatch` | bytes at fixed places, with the old bytes checked first | `native-make`, `native-apply` | `patches/native` |
| Java code | `.smalipatch` | one method of a dex file replaced, or lines put in after one instruction | `smali-apply` (needs `baksmali` and `smali`) | `patches/smali` |
| the app as a whole | `.apkdiff` | a list of what differs between your app and the built one, checked against both | `apk-make`, `apk-check` (need `aapt2`) | `patches/apk` |

The C# code of the game (`GameUpdate.dll`, `Assembly-CSharp.dll`) is changed by small programs, not by edit files: see `patches/dll/README.md`.

## Things to know

- **The decompile is not the original.** `unluac` reads bytecode and writes the source it thinks produced it. Most of the time that is right; sometimes it reads an expression wrongly. Read the decompiled function you change, and test the result in the game.
- **Decompiler fixes.** In a few places `unluac` writes Lua that does not compile (it leaves out the `end` of an `if`, for one). The edit file `decompiler_fixes.luafix` in the patch folder rewrites those places, and every command applies it right after the decompile, so what `decompile` prints is what patches are written against. A fix that finds nothing to change is skipped. To add one, write the lines that compile in its place in the same hunk format, with a comment that says what `unluac` got wrong.
- **Each patch is written against the decompile of the chunk as the patches before it left it.** The tools compile a patched chunk with its debug information, as the game's own chunks have it, so the next decompile shows the same names. `apply` decompiles the chunk again for every patch, and that is why the order of the numbers matters.
- **A change must stay inside one chunk's source.** Adding a new chunk to a pack, and replacing a function with its original bytecode (for the functions `unluac` cannot read), are not supported yet.
- **Tests** for these tools are in `tests/test_patching_*.py`. They use made-up Lua; the ones that run the real programs are skipped where Java, `unluac` or `luac` are missing.
