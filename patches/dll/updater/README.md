# The in-game updater

Every start of the game checks a signed list of releases on GitHub. If any of the game's files is behind, the game's own dialog says so and offers **Download** or **Quit**. Download fetches only the changes the files need and rebuilds them. A player never needs the desktop installer again for a patch, only for the first install or when a release says the installer must be run again.

It serves four targets from one release index format:

| target | where the code runs | how it is built in |
|---|---|---|
| Global Android | the C# class `Game.CeUpdate` inside `3_GameUpdate.dll` | `dll_chain.py updater_ce global` |
| CN Android | the same class, Chinese dialog texts | `dll_chain.py updater_ce cn` |
| hybrid iOS | the same class (HybridCLR interprets it) | `dll_chain.py updater_ce ios` |
| PC (Monolith launcher) | `installer/updrun.py`, run by the launcher with the kit's own Python | `installer/pcbuild.py` copies it into the kit |

Every update is mandatory. The game compares the server's manifest with its own record of the files, so a game whose files differ from the manifest cannot play: there is no "later" button.

## What the player sees

1. The game starts. Before its own update check, `Step()` of the updater runs (it is called at the head of `GameToLua.CheckUpdate.CheckUpdateMd5`, and that method is called again on every pass until `Step()` lets it through).
2. It downloads `index_<target>.txt` and `index_<target>.sig` from the release named `updates`, checks the Ed25519 signature, and looks at the real files. If every tracked file is at the newest release the game goes on.
3. If not, the game's own dialog shows the release name, the download size and the notes, with **Download** and **Quit**.
4. Download shows the progress in the game's loading text, then "update installed, please reopen the game" (the game may already have loaded files the update replaced).
5. A failed download or rebuild shows the reason with **Retry** and **Quit**; nothing is half applied (see *Safety* below).

No network, a missing index, or a signature that does not verify all mean the same: the update is skipped, a line goes to `ce_update_log.txt` in the update folder, and the game starts as it is. A player who is offline can always play what they have.

The texts are in `CeText.cs`, English for Global and iOS and Chinese for CN (the build symbol `TARGET_CN` selects them).

## How it decides what to do

There is **no state file** that says which release is installed. Each launch hashes the files the index tracks and compares them with the md5s the index lists for every release (`change=` lines). That way a half finished install, an older file copied back by the game's own import, or an update that never ran all look the same: the file is not at its final md5.

- A file not at its final md5 is rebuilt from the release it is really at, through every later step, in memory, each step checked against its md5 and size. Only the steps a file needs are downloaded, and each is checked against the SHA-256 in the signed index.
- A file that is none of the known releases (a player's own edit) stops the update with an error and nothing is touched.
- A file that carries the player's own server address (flag `ADDRESS`, set when the release is built) is skipped for a player who changed it.
- The game keeps records of its files (`update_version_md5`, `remote_version_md5`) and only loads a file whose md5 equals its record row, so the updater sets those rows to the final md5s.
- A file that exists only in the import folder (a fresh or half finished install) is rebuilt there, and the game's own import copies it as it always does. A stale import copy of a file rebuilt in the update folder is deleted, because the game would otherwise find a file of the right size and the wrong md5 there.
- The updater runs **first**, before the game's own check, because the game's check would try to download the changed files from the server and a manifest-only server cannot serve them.

`installer/updapply.py` is the reference for these rules (its header lists them in order). The C# code is its twin; `tests/test_updater_engine.py` runs every scenario through both and compares the files byte for byte.

### Safety

The new files are built and checked in memory before the first game file is touched. The changed files are then written with the old copies kept in a backup folder (`.ceu/`) and a journal, so a crash or an error puts the old files back. The next start finishes or rolls back an interrupted run before anything else.

## The release files

Built by `installer/updcli.py` (formats in `installer/updrelease.py` and `installer/updstep.py`, signing in `installer/updsign.py`):

- `index_<target>.txt`: first line `CEUI1`, then `target`, `baseline`, `latest`, `notes`, one `step=` line per step (from, to, size, SHA-256, URLs) and one `change=` line per file per step (step number, name, flags, md5 before, md5 after, size after). It lists every step since the baseline, so a game several releases behind applies them one after the other.
- `index_<target>.sig`: the Ed25519 signature of the index's exact bytes.
- `<target>-<stamp>.ceus`: one step, a plain binary format (the game has only the base library to read it with). Each file is removed, sent whole (zlib) or sent as a chunk delta against the file it replaces.

The index may list several URLs per step; the game tries them in order. Today all of them are GitHub release assets.

## Making a release

One-time, on your own machine:

1. `python installer/updcli.py keygen --private <file outside every repository> --public <file>`. The private key never goes into a repository. **Back it up**: without it no update can ever be signed again. The public key is printed as 64 hex digits.
2. Write the public key into `PublicKeyA` of `CeKeys.cs` (this folder) and `PUBLIC_KEY_A` of `installer/updrun.py`. `tests/test_updater_engine.py` fails if the two disagree. `PublicKeyB` is a second slot: to replace a key, publish an update signed with the old key that carries a game built with both.
3. Build the updater into each client's DLL with `dll_chain.py updater_ce`, put the DLLs back into their bundles (see `patches/dll/README.md`), and serve the bundles.

For every update, per target (`global`, `cn`, `ios`, `pc`):

```
python installer/updcli.py build --target global --baseline <stamp of a fresh install> \
    --from-stamp <old stamp> --to-stamp <new stamp> \
    --old-manifest <the server manifest before> --new-manifest <the server manifest now> \
    --old-root <folder with the old files> --new-root <folder with the new files> \
    --address-file <name> ... --notes "<what changed>" \
    --url-base https://github.com/Arke12917/Cerulean-Eternity/releases/download/updates \
    --previous-index <the published index_global.txt> --key <private key> --out <folder>
```

Then upload the three outputs to the `updates` release and check them with `updcli.py verify`.

- `--address-file` names each file that carries the server address (the address bundle `6712a057...ab` and the two Lua packs `71b12531...ab` and `eb6c8033...ab`). Mark them or a player on their own server gets their address overwritten. A consequence to know: such a file is skipped for those players, so a change inside a Lua pack (for example the friend-list fix) does not reach a player who changed the address; the installer has to be run for them.
- For the `pc` target add `--pc-scripts <Monolith scripts folder>`. The PC game holds the bundles repacked for Windows by the Monolith install script (`bulk_repack_win64.py`, function `pc_form`), so a PC step carries the repacked files, made by calling that same function. The repack gives the same bytes every time, so the old PC files and the new ones can both be made from the Android-form files.
- The server's own manifest (the one the game compares with its records) must equal the new files' md5s at the moment the index is published. That is why every update is mandatory.
- `--previous-index` keeps the earlier steps in the index. Without it the index starts again at `--baseline`.

## Keeping the C# in step with Python

The class is written in a plain subset of C#, because the tool that copies it into the game's DLL carries nothing else over: **no generics, lambdas, LINQ, nested types, string `switch`, static field initialisers or constructors, and no array literals with constant data**. Only base-library types (for example `System`, `System.IO`, `System.Net`, `System.Text`, `System.Threading`, `System.Security.Cryptography`, `System.Collections.ArrayList`, `DeflateStream`). The stub classes at the top of `CeUpdateCore.cs` stand for the game's own members (`GameToLua.CheckUpdate.ShowNotifyMsg`, `GameToLua.LoadDll.s_UpdateDir`, `Game.GameConfigs.GetImportFolder`, ...); `importhook/GateMerge.cs` maps them onto the real ones by full name. A construct the tool cannot carry fails the `ceupdate` step with a message naming it.

| file | what it holds |
|---|---|
| `CeUpdateCore.cs` | the stubs, the state machine (`Step()`), the check, the dialogs |
| `CeUpdateAssess.cs` | reading the real files against the index (twin of `updapply.assess`) |
| `CeUpdateApply.cs` | downloading steps, rebuilding files, writing with backup, record rows (twin of `updapply.update`) |
| `CeDelta.cs`, `CeEd25519.cs` | the chunk delta reader and the signature check (TweetNaCl's verify) |
| `CeText.cs` | the dialog texts per target |
| `CeKeys.cs` | the index address and the two public keys (set at the first release) |
| `harness/` | a desktop test program, not part of the game |

## Tests

`tests/test_updater.py` covers the Python side (signing, formats, builder, apply, failures, the PC runner). `tests/test_updater_engine.py` builds `harness/` (needs the .NET SDK, skipped without it) and runs the same scenarios through the C# code and the Python reference on two copies of one game folder: two steps from the baseline, one step, a current game, an old file put back, stale record rows, a half install with an import folder, an address file, an unknown file, three fresh-install cases. It also checks that the C# signature check and delta reader agree with Python.

## Checked on devices (2026-12-25, with a throw-away test key and a local server)

- Global Android: dialog, download of a 6.3 MB step (Lua pack and veil bundle), rebuild, record rows, game continues; also the two failure cases (an older pack put back with the record row old; the pack gone from the update folder and present only in the import folder).
- hybrid iOS (iPad): both files rebuilt exactly and both records patched (updater phase).
- CN Android (the repackaged CN app): Chinese dialog and texts, both files rebuilt exactly, both records patched (updater phase).
- PC: `updrun.py check`, `apply`, `check` with the kit's embedded Python on real PC files; the launcher's C# wrapper (Monolith `CeUpdater.cs`) through a console test program. The launcher window itself has not been run.

Not done yet: a real signing key, the published `updates` release, and a run against the real server.
