# The installer

The installer turns your own copy of Black Beacon into a copy that plays on a Cerulean Eternity server. It never contains the game: it reads **your** game files, applies a small data file (the `.bbp` "installer data", from the Releases page) and writes a new install folder, a patched APK, or an iOS app.

It comes in two forms that run the same engine:

- **The desktop installer** (Windows, macOS, Linux): `CeruleanEternityInstaller.exe` from the Releases page, or `python gui.py` from this folder.
- **The Android app** (for Android phones): `CeruleanEternityInstaller.apk` from the Releases page.

## For players

1. Download the installer for your computer or phone, and the installer data for your version (`payload_global.bbp`, `payload_cn.bbp` or `payload_ios.bbp`) from the Releases page. Put the data file in your Downloads folder, or next to the program: the installer finds it by itself.
2. Open the installer and choose Android, iOS or (on Windows) PC. For Android choose the version (Global or CN) next.
3. Point each row at your own original game files when asked. The installer says which file is wrong if one does not match.
4. Choose where to write the result and press **Start**. A full install takes a while (10 GB or so); an update is much smaller.
5. Android: install the APK the installer wrote (the Android app has an "Install APKs" button). iOS: use "Move Files to Device" in the desktop installer to copy the folder to the iPad over USB, then trust the server certificate as the installer's README tells you.

**PC (Windows).** This option does both steps of a PC install in one run: it patches the Global game exactly as the Global Android option does, and then installs the result as the Monolith PC launcher. It uses `payload_global.bbp` and asks for the same Global rows, plus an optional folder with the two CRIWARE DLLs (without them the PC game has no sound or video). It needs an internet connection, .NET 9 and about 20 GB of free space while it runs. When it finishes, start `BlackBeaconLauncher.exe` from the output folder: the launcher already counts as installed, so you do not repeat the install there, and later it offers the releases' game and launcher updates as updates. The launcher's updates come from the latest release of `Arke12917/Monolith-WinHost`, and so does the program set this option installs (the "PC kit", `BlackBeacon_PC_Kit.zip`, named by the `kit` entry in that release's `manifest.json`), so both always agree.

The default server is the one named inside the data file. If you run your own server, type its address in the "Server address" box.

## Where the pieces are

| file | what it does |
|---|---|
| `gui.py`, `theme.py`, `choices.py` | the desktop window, its look, and the choices it asks for (shared with the Android app) |
| `install.py` | the engine: scans your files, builds each output file, checks it, writes a manifest |
| `payload.py`, `ops.py`, `pools.py` | the installer data file, how one of its rows is turned into a file, and how your files are found by content |
| `chunkdelta.py`, `packfile.py`, `packpatch.py`, `plainbundle.py`, `rawconfig.py`, `composed.py` | the patch formats for game bundles and Lua packs |
| `ziprecipe.py`, `apkbuild.py`, `apksign.py`, `axmledit.py`, `urlfix.py` | rebuild, merge, edit and sign the Android APK |
| `iparecipe.py`, `ipasign.py`, `ioscert.py`, `devicecopy.py`, `devicewin.py` | the iOS app, the server certificate, and the USB copy to the iPad |
| `pcbuild.py` | the PC option: downloads the Monolith PC kit, runs the patching, applies the Black Florence veil edit file (`patches/assetbundle/005_...`) to the patched body bundle, runs the kit's install script, writes the launcher's version record (desktop only) |
| `updsign.py`, `updstep.py`, `updrelease.py`, `updapply.py`, `updcli.py`, `updpc.py`, `updrun.py` | the in-game updater's release side: signing, the step and index formats, the builder (`updcli.py build`), the reference apply code, and `updrun.py`, the runner the PC launcher starts (copied into the PC kit by `pcbuild.py`). The game's own C# updater is in `patches/dll/updater/`, whose README is the full description |
| `addressfix.py`, `luakey.py`, `servermanifest.py`, `updatecheck.py` | the server address, the game's Lua key (read from your own files), the manifest for your own server, the check that the data file is current |
| `android_app/` | the Android app (a Gradle project that runs this same engine through Chaquopy) |
| `assets/` | the installer's icon and logo |
| `devtools/` | for whoever makes the installer data files and the icons (players never run these, see below) |

## Making the installer data files (`devtools/`)

A `.bbp` is built from the original game files of the person who makes it, so this only works where those files are. Every path is under one folder, `D:/Beacon` by default; set `BEACON_DEV_ROOT` to use another (`devtools/devpaths.py` lists what is expected where). The tools that read bundles need UnityPy and run under WSL here.

| step | tool | what it does |
|---|---|---|
| 1 | `recipe.py <target>` | for every file the server serves: copy it from a pool, patch it from a same-named file, or ship it |
| 2 | `measure_rows.py` | finds the cheapest base file for every patch row |
| 3 | `new_row_sources.py` | finds how much of every new file is reused game content (rebuilt from the player's files) and how much is our own art (shipped) |
| 4 | `build_payload.py <target>` | writes the `.bbp`; `--only` builds some rows, `--apks-only` the APK recipes |
| 5 | `check_payload.py` | checks that every row still matches the server's manifest; run it after every deploy |
| edit | `payload_edit.py` | changes one part of a finished `.bbp` (the address row, the APK recipes, the certificate, the iOS recipe, the manifest, one row) without a rebuild that takes hours |
| other | `rebuild_check.py`, `fix_cn_icons.py`, `make_icons.py` | proves rows rebuild byte for byte, repairs the CN app icon, and makes the icons from one logo |

## Building the desktop program

You need Python 3.12 or newer.

```
pip install -r requirements.txt pyinstaller
python build_exe.py
```

The program is written to `installer/dist/`. It is built for the system you run it on (a `.exe` on Windows). To check a build without opening a window: `CeruleanEternityInstaller.exe --selftest result.txt`, then read `result.txt`; it must end with `SELFTEST OK`.

## Building the Android app

You need JDK 17 or newer, the Android SDK (platform 35, build-tools 35.0.0) and Gradle 8.9. There is no Gradle wrapper in the folder, so call Gradle yourself:

```
cd installer/android_app
echo sdk.dir=C:/path/to/Android/sdk > local.properties
gradle assembleRelease
```

The APK is written to `app/build/outputs/apk/release/`. The build copies the engine from `installer/*.py` (every module except the desktop-only ones, see `copyEngine` in `app/build.gradle`), so there is one copy of the code.

To sign the release build, make a keystore **outside this repository** (`keytool -genkeypair -v -keystore release.jks -alias ce -keyalg RSA -keysize 2048 -validity 10000`) and a file `~/.cerulean_eternity/release.properties` (or point `CE_RELEASE_PROPERTIES` at one) with `storeFile`, `storePassword`, `keyAlias` and `keyPassword`. Keep a backup of the keystore: an Android update only installs over an app that was signed with the same key. Without that file the release APK is not signed and Android will not install it.

## Tests

`tests/test_updater.py` and `tests/test_updater_engine.py` check the in-game updater (the second runs the C# code against the Python reference and needs the .NET SDK). `tests/test_payload_tools.py` checks the recipe, the payload check and the payload edits. `tests/test_installer.py` (run with the other tests, see the main README) checks the engine with made-up files: the patch format, the APK recipe and merge, the APK signature, the installer data file, the iOS certificate step, the USB copy against a stand-in device, and a small whole install. `tests/test_pcbuild.py` checks the PC option against a made-up release and kit: the manifest, the kit download and its checks, the launcher's saved state and the whole run with stand-in steps.
