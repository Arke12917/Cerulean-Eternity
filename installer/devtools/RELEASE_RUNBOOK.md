# Releasing a new patch set

The order of one release with the in-game updater, from the change to the check afterwards.
`release_patchset.py` (this folder) does the server side of steps 4 and 7; `installer/updcli.py` makes the signed updater files (step 5); `build_payload.py`, `payload_edit.py` and `check_payload.py` make the installer payloads (step 3).
Every command below that changes something outside your computer shows its plan first and only runs with `--go`.

## What can ship this way
Everything that lives in the game's update folder: asset bundles, Lua and luaconfig packs, the address bundle's content (not its address), the game DLL bundles.
It cannot ship: the APK, the IPA, native libraries outside the update folder. Those need a new installer build.

## The rule that caused the 2026-12-25 lockout
The patch set stamp is in two places that must always change together: the `res_version` chunk inside the luaconfig pack (what the game reports at login) and `res_version_stamps` in the server settings (what the server accepts).
Changing the setting alone refuses every player with error 90008. Step 1 makes the client side, step 7 the server side, and step 7 must not run before steps 3 and 6 are done.

## Steps

1. **Make the change and the stamp.** Write the patch in `patches/`, plus the next stamp step in `patches/luaconfig/` (copy `187_resversion3.luapatch`; the hunk matches the chunk's decompile after the step before it, so read it with `patching.cli` first). Apply it to each target's served root (Global overlay, CN root, iOS root). PC gets the Global files through the Monolith repack.
2. **Pull the live server files** of each target to a folder `live/<target>/` (`update_version_md5`, `update_version_md5.md5`, `patch_set.json` from `/srv/beacon/<target>/`). Keep a copy: they are the "old manifest" of step 5.
3. **Rebuild the changed payload rows** for all three targets, never renumbering blobs:
   `python build_payload.py <target> --out <new payload> --only <row prefix>` for each changed file, then `payload_edit.py` to merge the rows into the release payload, then `check_payload.py <payload>` (must say all rows match). A pack row with no address rewrite keeps the recipe's old md5 and size: set them from the served file.
   Prove each changed row rebuilds from the player's ORIGINAL file to the manifest md5 (`rebuild_check.py`).
4. **The new server manifests:**
   `python release_patchset.py manifests --live live --payload global=<p> --payload cn=<p> --payload ios=<p> --row <changed file name> ... --stamp HY-YYYY.MM.DD-N --out new`
   It swaps only the named rows (refuses an unknown file or any other difference), and writes the manifest, descriptor and `patch_set.json` of each target. Open `new/<target>/patch_set.json` and look at the stamp.
5. **The signed updater files**, per target (`global`, `cn`, `ios`, and `pc` with `--pc-scripts`): `installer/updcli.py build ...` as in `patches/dll/updater/README.md`, old manifest = the live one of step 2, new manifest = `new/<target>/update_version_md5`, `--previous-index` = the published index, `--address-file` for the address bundle and the two Lua packs. Then `updcli.py verify` on each index.
6. **Release the payloads and installer.** Upload the new `payload_*.bbp` and a new `SHA256SUMS.txt` to the release (`gh release upload ... --clobber`), then download them again and run `sha256sum -c`. Rebuild the installer exe too if installer code changed.
7. **Go live, in this order, within a few minutes:**
   a. `python release_patchset.py deploy-aws --host <h> --user ubuntu --key <pem> --out new --old-stamp <old> --new-stamp <new>` (add `--go` after reading the plan). It backs the live files up on the server, installs the manifests, changes the stamp, restarts the four services and reads the live descriptors back.
   b. `python release_patchset.py publish-updates --repo Arke12917/Cerulean-Eternity --tag updates --folder <updcli output> --go`. Step files go up first, then indexes and signatures.
   The server manifest must already be the new one when the index is published, so a game that applies the step does not then see a manifest that disagrees with its files.
8. **Check.** Fetch the published indexes and run `updcli.py verify`. Start a game or `updrun.py check` on a copy that has the old files: it must take the step and log in. A fresh install from the new payload must log in too. Then record the release in the Alive_Beacon docs.

## If it goes wrong
- Players refused with 90008 after a deploy: the stamp in the settings and the game's chunk disagree. Put the settings back from `backup_<stamp>/settings.json` on the server (`sudo cp`, then restart `cerulean-eternity`).
- A wrong manifest: copy the files of `backup_<stamp>/<target>/` back to `/srv/beacon/<target>/` and restart that target's resources service.
- A bad step: upload an index without it (build it again with `updcli.py build --previous-index` of the older index).
