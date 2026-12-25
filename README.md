# Cerulean Eternity

![Cerulean Eternity](art/readme_logo.png)

*"Time, so fragile yet unpredictable. I used to believe it flowed like a river... But I forgot... rivers turn to clouds, and rain falls to earth..." - Ji Xia*<br>
All that he believed lost forever has transmuted into snow, gently settling back onto his shoulders, as if they had never departed. (7-23, Forsaken Eternity)

Named after the anomalous cerulean water in the final chapter of Black Beacon's Qian arc, **Cerulean Eternity** (CE) is a private server + modified mobile client that makes the game playable again after it's end of service in late 2025. Despite the short run time, Black Beacon has become unforgettable to some garnering a special place in the hearts of players. Even if the game's true potential can never be realized, It will remain forever preserved just as Ji Xia himself attempted to preserve the city and people of Qian.

[Click here for Quick Start guide](#running-the-game)

## What is here

- `server.py` starts the whole server in one process. It runs two listeners: the **gate** (login, accounts and most requests; port 8888 by default) and the **fight server** (rooms and combat; port 8889 by default).

- `core/` holds the small shared pieces: the message router, the packet reader, and the reward and result types.

- `features/<name>/` holds one game feature each, such as mail, the bag, the shop, Tome of Fate or Brute Force. A feature is laid out the same way everywhere: `data.py` for its tables, `rules.py` for its decisions (no network in them), `gate.py` for the requests it answers, and `fight_*.py` when it also acts inside a fight.

- `gate/` and `fight/` hold the two listeners and what they share: the connection, the login, the account store and the saved account data (`gate/account_data/`).

- `resource-server/` is the update server: it serves the game's file list and, optionally, the game files themselves, see "The update server" below.

- `installer/` is the installer players use: a desktop program and an Android app that turn your own copy of the game into one that plays on this server. See `installer/README.md`.

- `patches/` holds the client patches as readable edit files: `patches/lua/README.md` (the game's Lua code) `patches/luabehavior/README.md` (its behaviour scripts), `patches/luaconfig/README.md` (its data tables), `patches/dll/README.md` (its C# code; `patches/dll/updater/README.md` is the in-game updater that brings the game's files up to date from a signed release list), `patches/assetbundle/README.md` (its asset bundles), `patches/native/README.md` (the native libraries of the Android app and of the iOS app) `patches/smali/README.md` (the Android app's Java code), `patches/apk/README.md` (how the Android app is put together) and `patches/ios/README.md` (the hybrid iOS build).

- `patching/` holds the tools to change the game's own files (its Lua code, asset bundles, native libraries and Java code) and to write each change down as a small readable file, applied to your own copy of the game. See `patching/README.md`.

- `art/` holds the extra art used for this project: e.g. the new title logo, chat stickers etc.

- `tools/` holds the server owner's tools. `tools/notice_admin.py` adds, lists and removes the notices players see (the title screen's announcement and the hub's Notice window).

- `deploy/` holds the Linux service files and the public server certificate (`deploy/certificate/`) that iOS devices must trust.

- `tests/` holds the unit tests.

  
## What is not here

The original game and its files are not distributed here. You need your own copy.

The server also reads the game's data tables from `gate/data/` (and six tables in `gate/`). They come from the game itself, so they are not in this repository either. `tools/gamedata/` builds them from your own client files (the hand-written fields of some files are kept apart as overlays), and ships only the 52 files that are written by hand (see its README).

Note: Resume Points are currently only fully enabled/tested for chapters 1 to 3 and core game-modes e.g. Tome of Fate. Chapters 4 to 8 and the side stories do not have resume logic, when resuming from a disconnect/force quit the stage starts from the beginning.
## Running the game

I will assume you came here from the "Quick Start" link.

If all you want is to play the game, you do not need to host your own server. There is a publicly available one which is set in the installer by default. A more detailed explanation of how the installer works is available at `installer/README.md`.

You will need your own copy of the game and it's asset files (they will NOT be provided). The process differs based on installer type and platform, but the end result is largely the same and any client will connect so long as the version matches what the server requires. This section here will only give you the minimum steps required, when using the installer if there are settings you don't understand leave them alone.

Each installer is designed to create one of the following builds:

### CN Android:
- Pros: requires the least amount of files (just CN .apk and game files)
- Cons: hope you can read Mandarin!

### Global Android:
- Pros: you can actually read the text (and get an easter egg in 6-18?)
- Cons: still requires the CN files in order to get all the missing content backported

### Windows PC (Global):
- Pros: same as Global Android, but now runs natively on PC (no emulator)
- Cons: still requires the CN files AND Criware files (optional if you want audio)

### iOS (Hybrid):
At the point of designing the project it was believed the global IPA was lost to time, as such it uses a combination of the CN IPA but with global resources. Visually to you it will appear no different.
- Pros: you can play on an apple iPhone/iPad (arguably the best performance) with the same experience as Global Android.
- Cons: STILL requires the CN android files to backport, doesn't have a dedicated on-device installer, requires sideloading (which means a desktop and re-signing every 7 days if your apple account isn't in the developer program) AND installation of a profile that trusts the game server
- TLDR: PAIN IN THE A**

Jump to the relevant section:

- [Modified Client via desktop installer](#modified-client-via-desktop-installer-iosandroid)
- [Modified Client via mobile installer (Android only)](#modified-client-via-mobile-installer-android)

### Modified Client via desktop installer (iOS/Android/Windows)

1. Go to the releases page and download the latest "CeruleanEternityInstaller.exe"
2. Run it, (it is standalone) And pick your device. The process and files needed will vary so follow with the relevant steps for the device of choice

#### Windows PC:

3.   download the latest "payload_global.bbp" from the releases and select it under "Payload File" in the installer. Under "Your original game files" provide the link to: Global game files, global XAPK or .apk, CN game files (under files/update), CN .apk and optionally the location of Criware files (cri_mana_vpx / cri_ware_unity) for working audio
4. Under "Output Folder" provide an output directory where the modified game files will be placed.
5. Click Start and wait for the process to finish
6. When done, go to the output folder location and open "BlackBeaconLauncher.exe"
7. The monolith launcher should open and already show "Play". The game should run without needing another install process

    NOTE: The client may startup in chinese, go into the settings and set the lanuguage to english.
8. The game is now installed, create your account with a username and password (the password is encrypted, but it is good practice to use a unique one). **DO NOT FORGET YOUR PASSWORD**, the game provides no recovery option for security reasons.
9. Enjoy the intro fellow seer.

#### Android:

1.  Choose GLOBAL or CN:
	-  For CN, download the latest "payload_cn.bbp" from the releases and select it under "Payload File" in the installer. Under "Your original game files" provide a link to: the CN game files (under files/update) and CN .apk
	- For GLOBAL, download the latest "payload_global.bbp" from the releases and select it under "Payload File" in the installer. Under "Your original game files" provide the link to: Global game files, global XAPK or .apk, CN game files (under files/update) and CN .apk
4. Under options pick either "Full install" (first time installation) or "Update" (updating to a newer released version .bbp)
5. Under "Output Folder" provide an output directory where the modified game files will be placed.
6. APK signing key: (leave blank for first install, it gets created under your user directory in `.cerulean_eternity/signing.pem`)
	4.5 IF UPDATING: you MUST provide the link to SAME apk signing key you used to install, otherwise you will need to do a full re-install.
7. Click Start and wait for the process to finish
8. When done, copy over the folder where the output files are onto the Android device.
9. Install the .apk (ignore any warnings about unverified installs)
10. Open the game, you will be prompted to select the folder which contains the modified asset files. Do not delete this folder, (the game will move the files into it's internal directory). If the game can't find the folder it will keep re-prompting you, so pick a permanent location.
11. The game is now installed, create your account with a username and password (the password is encrypted, but it is good practice to use a unique one). **DO NOT FORGET YOUR PASSWORD**, the game provides no recovery option for security reasons.
12. Enjoy the intro fellow seer.

### iOS:

3.  Pick "Patch IPA and Files"
4. Download the latest "payload_ios.bbp" from the releases and select it under "Payload File" in the installer. Under "Your original game files" provide the link to: Decrypted CN IPA, GLOBAL iOS game files, CN game files (android, under files/update) and CN .apk
5. Under options pick either "Full install" (first time installation) or "Update" (updating to a newer released version .bbp)
6. Under "Output Folder" provide an output directory where the modified game files will be placed.
7. Click Start and wait for the process to finish
8. In the output folder, you will see a "Cerulean_Eternity_server.cer" file. you MUST install this on your iOS device, otherwise the app will reject a connection to any server. the easiest way to get it on your device is emailing it to yourself. After that, tap to install the profile.
9. Tap Allow when it says "Profile Downloaded". Then go to Settings > General > VPN & Device Management (on older iOS: Profiles), tap the downloaded profile, Install, enter your passcode, Install again.
10. SEPARATELY: Settings > General > About > Certificate Trust Settings. Under "Enable full trust for root certificates" switch ON "bbglobal-test-cdn.glohow.com". Installed but not trusted is not enough, the game then still shows a network error.
11. Now connect your iOS device to your desktop, use a tool like "Sideloadly" to install the modified IPA (from the output folder) using your own Apple id/password. (If you don't know what "sideloading" is, look up a short tutorial guide it's not that complicated).
12. Click "back" in the installer and click "Move Files to Device". This will open up the app's internal/sandboxed directory. If your device is not detected even after refreshing, you need to install iTunes and it's drivers or use external software like 3UTools.
13. Drag the "Asset Files" folder in the output directory directly into the window, (or click add folder to select the path manually). It will ask if you want to copy over the files, confirm.
14. Open the game, you will be prompted to select the folder (should be "Asset Files") Do not delete this folder, (the game will move the files into it's internal directory). If the game can't find the folder it will keep re-prompting you, so pick a permanent location.
15. The game is now installed, create your account with a username and password (the password is encrypted, but it is good practice to use a unique one). **DO NOT FORGET YOUR PASSWORD**, the game provides no recovery option for security reasons.
16. Enjoy the intro fellow seer.


## Modified Client via mobile installer (Android)

1. Go to the releases page and download the latest "CeruleanEternityInstaller.apk" and install it on your android device.
2. Open the app and Choose GLOBAL or CN:
	-  For CN, download the latest "payload_cn.bbp" from the releases and select it under "Payload File" in the installer. Under "Your original game files" provide a link to: the CN game files (under files/update)  and CN .apk
	- For GLOBAL, download the latest "payload_global.bbp" from the releases and select it under "Payload File" in the installer. Under "Your original game files" provide the link to: Global game files, global XAPK or .apk, CN game files (under files/update) and CN .apk
3. Under options pick either "Full install" (first time installation) or "Update" (updating to a newer released version .bbp)
4. Under "Output Folder" provide an output directory where the modified game files will be placed.
5. APK signing key: (leave blank for first install, it gets created under `/storage/emulated/0/CeruleanEternity/signing_key.pem`)
	6.5 IF UPDATING: you MUST provide the link to SAME apk signing key you used to install, otherwise you will need to do a full re-install.
6. Tap Start and wait for the process to finish
7. When done, there will be an option to install the main game .apk from within the app. it will open settings, grant permission and tap install.
8. Open the game, you will be prompted to select the folder which contains the modified asset files. Do not delete this folder, (the game will move the files into it's internal directory). If the game can't find the folder it will keep re-prompting you, so pick a permanent location.
9. The game is now installed, create your account with a username and password (the password is encrypted, but it is good practice to use a unique one). **DO NOT FORGET YOUR PASSWORD**, the game provides no recovery option for security reasons.
10. Enjoy the intro fellow seer.

## Running a server

The code is developed on Python 3.14. `pycryptodome` is optional: with it the stream cipher is faster, without it a slower pure-Python version is used (`pip install pycryptodome`).

1. Copy `settings.example.json` to `settings.json` and set `public_host` to the address the game will connect to. Without the file the server uses `127.0.0.1`, which only this computer can reach.

2. Run `python server.py`. The options `--host`, `--gate-port` and `--fight-port` change where it listens.

### On Linux (Tested on Ubuntu)

The server runs the same on Linux; it was tested there on Python 3.12 (all tests pass, and the recorded end-to-end scenarios give the same results as on Windows, apart from timer pushes that land a moment apart and a change made in the last second before a stop, see below). 

An example systemd setup:

1. `python3 -m venv venv && venv/bin/pip install -r requirements.txt`

2. Copy `deploy/linux/cerulean-eternity.service` (and `cerulean-eternity-resources.service` for the update server) to `/etc/systemd/system/` and adjust its paths and user.

3. `systemctl enable --now cerulean-eternity`. `systemctl stop` sends SIGTERM, on which the server saves every changed account before it exits.

What differs from Windows: a second server on a busy port fails to start (Windows lets it listen silently), file names are case-sensitive (the update server must find each file under exactly the name in its manifest), and the day limits that use the server's local time (gifts, birthdays) follow the machine's time zone, so set it on purpose. A change made in the last second before a stop may not be saved, on either system (a known problem; it shows more often on Linux), so give the server a few seconds after the last play.

### The update server

The game asks the update server for a file list (the manifest) and downloads what differs from its own copy. The server can run in two ways:

- With `--root` (and `--overlay` for patched files) it serves the manifest and the game files themselves.

- With `--manifest-only --root <folder>` it serves only the manifest and its descriptor, and answers every game file with 404, so a host needs none of the game's files. The files are then put on the device by an installer, which also writes the matching local record so the game never tries to download them. (This is the mode the current publicly hosted server uses)

`resource-server/build_manifest.py` makes that folder from an update root: `python build_manifest.py --root <root> [--overlay <patched files>] --out <folder> --patch-set <stamp> --target global`. It merges the overlay the way the server does, writes `update_version_md5`, `update_version_md5.md5` and `patch_set.json`, and with `--check-files` (add `--hash` for checksums) refuses to write when a listed file is missing or differs.


The patch set stamp is what the game reports as `res_version` when it logs in. To make the server refuse a game whose files are of another patch (error 90008), 
set `res_version_stamps` in `settings.json`,
for example `{"global": "HY-2026.12.05-1", "cn": "HY-2026.12.05-1", "ios": "HY-2026.12.05-1"}`. A build that is not named is not checked, and with no setting nothing is checked.

  
#### Notable default limits (can be reconfigured):

 - One address may hold 4 connections on the gate and 4 on the fight port 
 - A connection that has not logged in is dropped after 15 seconds of silence 
 - 5 wrong passwords in a row lock an account, or an address, for 10 minutes (error 90009) 
 - One network address may make a max of 5 accounts (error 90010) 
 - The store holds up to10000 accounts (`BEACON_MAX_ACCOUNTS`). 
 
 If you wish to whitelist addresses such that the limits don't apply (e.g. your own, to make test accounts) use `settings.json`, 
 for example `"unlimited_addresses": ["203.0.113.7"]`


#### Notices:

`python tools/notice_admin.py cdn-add-md notice.md` turns a Markdown file into an announcement with the game's rich text and writes it to `resource-server/notice/release/maintenance_notice.json`, which the update server reads for every request. 

`list`, `add` and `remove` do the same for the hub's notices (`gate/data/notices.json`, read at every login). The text may carry TextMeshPro tags such as `<b>` and `<color=#RRGGBB>`.

Each account is kept in its own files under `gate/` (`profiles`, `warehouses` and `accounts`), and changes are written out about once a second.

Joint Operations (co-op, in `features/coop/`) is off for everyone until you list accounts in `gate/coop_trace.json`, for example `{"accounts": ["alice", "bob"]}`, or write `{"all": true}`. The file is read at every login, so no restart is needed.

  
## Tests

```

cd tests

python -m unittest discover -s .

```

The tests use made-up data and stand-ins for the network and the storage, so they need neither the game data nor a running server.


## Working on the code

Read [CONTRIBUTING.md](CONTRIBUTING.md) before you add or change code: it says where a feature goes, how functions and comments are written, and what to check before a commit. **(Yes, this means if you are using an agent to help you it should be aware of/pointed towards these rules as a pre-requisite).**

Every function and every declaration has a short comment above it that says what it is for and, for a value, why it has that value. Please keep to that when you add code. `ruff` is the linter. Functions carry type hints wherever `mypy` accepts them without new errors; the two session classes are not typed yet, because their login-time fields start as `None`.

The behaviour of the server is checked against recordings of the original server by a separate harness that is not part of this repository, so a change that only moves code around should not change what the server sends or saves.

## License

The code and the documentation are under the [MIT license](LICENSE). That covers the code only: the game and its content, everything in `art/`, and the installer data files are not covered, and other people's libraries keep their own licenses (the desktop installer program bundles a GPL-3.0-or-later library, so that program is distributed under the GPL). [NOTICE](NOTICE) has the full list.

## Disclaimer

This is an unofficial, non-commercial fan project. It is not affiliated with or endorsed by the developers or publishers of Black Beacon. All rights to the game and its content belong to their respective owners.

AI agents were used responsibly as tools to aid reverse engineering, testing and assisting creation of the desktop/mobile installers. All code written has been checked by a human developer ensuring that it follows at the very least OOP, DRY and SOLID principles such that the output is human-readable. This project's main repository will not devolve into unmaintainable slop.

Chapter 8, Balalaika and Zhantan story/lore never had official english translations and so the Global Android/Hybrid iOS installs have that content machine translated. I have checked it such that it makes sense but have also intentionally NOT rewritten/altered the sentence structure/word choice. I have opted as such to maintain the original writer's intent as my mandarin skills boil down to "barely functional". 

The extent of my text additions is limited to crowd idle chatter in a chapter 8 stage replacing developer placeholders (it will be obvious). Black Florence (the bonus reconstructed character from unreleased datamines) had no skill names/descriptions whatsoever, those were my own choice and the same applied with her gacha banners and achievements.

Naturally, that means there are no translations for any other languages either. If there is someone else who is proficient in BOTH Mandarin and another global language who wishes to provide a better (NOT machine) translation, the CN Android build exists for this purpose. I will happily credit you and replace/add the relevant language.