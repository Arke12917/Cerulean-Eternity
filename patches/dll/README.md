# The DLL patches (GameUpdate.dll and Assembly-CSharp.dll)

The game's code is .NET programs stored as text assets in bundles: the updater `3_GameUpdate.dll` (bundle `b0f3320f...ab`) and the game itself `8_Assembly-CSharp.dll` (bundle `7e7a3c98...ab`). These patches change it so the game takes its files from the folder the installer wrote, asks for a patched address bundle, and shows our name on the download screen. They are IL edits written with [dnlib](https://github.com/0xd4d/dnlib). Unlike the Lua patches they are **not** edit files of decompiled source: the game's own types (`hive.*`, `GameConfigs`, `LoadDll`) cannot be resolved by a C# compiler, so the program that edits the IL is the patch, and each one is a small, commented C# program.

| folder | what it is |
|---|---|
| `verlabel/` | mode `verlabel`: the download-screen text `Ver:` becomes `Cerulean Eternity `. Mode `iosinit`: the iOS client initials `CNiOS` become `HY-iOS`. Mode `ildump`: prints a type's instructions, for a before/after diff. |
| `importhook/` | mode `import`: `GetAssetBundleFileUrl` takes a file from the import folder when it is there and its md5 matches. Mode `addressgate`: the patched address bundle is required (a dialog asks for the folder when it is missing). Mode `gate`: copies the import-folder rules of `importhook/gate/ImportGate.cs` into the DLL. Mode `regate`: replaces the bodies of that class in a DLL that already has it. |
| `importhook/gate/` | `ImportGate.cs`, a plain C# class compiled alone; `gate` copies its IL into the DLL. |
| `updater/` | the in-game updater, `Game.CeUpdate` (Global, CN and iOS): checks a signed release index on GitHub at every start, asks the player with the game's own dialog and downloads and applies the update steps. `importhook` mode `ceupdate` copies it into `3_GameUpdate.dll`. Its own README says how it works and how a release is made. |
| `logopatch/` | hybrid iOS: mode `logo` (the Global boot logo sequence) and `movie` (the download-screen movie always takes the Hive branch). |
| `enumfix/` | hybrid iOS: generic types over the enums `SDKType` and `LanguageType` become generics over `Int32`. The iOS app has no native code for the first kind, so it crashed when it loaded the updater. Only signatures change, no instruction. |
| `hivelogin/` | Global Android, `Assembly-CSharp.dll`: the Hive sign-in callbacks of `HiveSDKManager.Login` skip the `playerId` store when the `PlayerInfo` argument is null (it is, on a re-signed build, which crashed the first login). |
| `scenelight/` | Global Android and hybrid iOS, `Assembly-CSharp.dll`: copies the `SceneLight` type (the writer of the four torch-light shader globals chapter 8 needs) out of the CN game's own `Assembly-CSharp.dll`. Modes `probe`, `patch`, `verify`. |
| `moviegate/` | CN Android: `PlayMovie` and `SetUIVisibleWithMoviePlay` also accept `s_GameSDKType == 0` (the TSI SDK), so the download-screen movie plays. Written with Mono.Cecil. |

## Apply

You need the .NET 8 SDK. Read `3_GameUpdate.dll` out of your own copy of the bundle, then:

```
python patches/dll/dll_chain.py updater <global|cn|ios> <original 3_GameUpdate.dll> <patched dll to write>
python patches/dll/dll_chain.py updater_ce <global|cn|ios> <original 3_GameUpdate.dll> <patched dll to write>
python patches/dll/dll_chain.py assembly <global|cn|ios> <original 8_Assembly-CSharp.dll> <patched dll to write> <CN game's 8_Assembly-CSharp.dll>
```

`updater_ce` is `updater` and then one more step, `importhook ceupdate`, which copies the in-game updater (`updater/`) in and makes it run at the start of the game's own update check. It is a separate kind so the checked results below stay true. It refuses to run while `updater/CeKeys.cs` holds no signing key, and it builds the updater once per client (the build symbol `TARGET_CN` or `TARGET_IOS` picks the index name and the Chinese texts).

For `assembly`, Global runs `hivelogin` then `scenelight`, iOS runs `scenelight`, and CN needs nothing (the copy is the original). The CN DLL (fifth argument) is the source of the `SceneLight` type. The script builds the programs into `patches/dll/.build/` the first time and applies the client's steps in order: Global `verlabel`, `import`, `addressgate`, `gate`; CN the same after `moviegate`; iOS `enumfix`, `logo`, `movie`, `verlabel`, `iosinit`, then `import`, `addressgate`, `gate` (the iOS input is the DLL of the CN app's own IPA). The patched DLL goes back into the bundle through the installer's bundle rebuild.

## What has been checked

Each chain was run on the original DLL of the client and the result compared with the DLL the server ships.

| DLL | client | input | result |
|---|---|---|---|
| updater | Global Android | the Global game's DLL | byte for byte the same (md5 `0678E071BA13408BF974532CBEC8CB44`) |
| updater | CN Android | the CN game's DLL | byte for byte the same (md5 `958CBD592580ED81F43C7958D4522217`) |
| updater | hybrid iOS | the DLL of the CN app's IPA | byte for byte the same (md5 `E46610DB29465A2589FA0DCB11F84B2D`); the stages also match the md5 of the shipped history: `enumfix` `26C5368B`, `logo` `86CF1F51`, `movie` `1EF2589A`, `verlabel` `EAC4976E`, `iosinit` `FB6652D4` |
| updater_ce | Global Android | the Global game's DLL | the `updater` result and the updater class, byte for byte the same as the earlier hand-run merge of the same engine build (md5 `E4F0F8CA40631495FAFFDF96454D0461`, built with a throw-away test key). The CN and iOS runs were made too and finish; they have no earlier DLL to compare with. |
| assembly | Global Android | the Global game's own DLL, before any patch | byte for byte the same (md5 `A91610E153F587E8D0E1B0B5B705FF71`) |
| assembly | CN Android | the CN game's DLL | the same file (md5 `12EECF1FE06334910C0FACED6AF17CD0`) |
| assembly | hybrid iOS | the DLL of the CN app's IPA | byte for byte the same (md5 `FA6FE72C15C5064A573A726EC1BB0E6A`) |

The Global `hivelogin` step alone gives a DLL whose decompiled C# is the same, file for file, as the DLL that was edited by hand in dnSpy (2,288 files, no difference); the bytes differ only because another program wrote the file.

The DLL goes back into its bundle through the installer's bundle rebuild, which is checked there, not here.
