# The hybrid iOS build

The iOS build is the **CN app** (1.2.230, from the player's own decrypted IPA) with the **Global content** (the Global asset bundles, converted for iOS, and the Global Lua packs) on top. Nothing of it is signed: sign it with your own certificate.

| layer | where it is described | form |
|---|---|---|
| Lua packs (`luagame`, `luaconfig`, `luabehavior`), iOS rows | `patches/lua/`, `patches/luaconfig/`, `patches/luabehavior/` (target `ios`) | edit files, checked against the shipped packs |
| game code: `GameUpdate.dll` (enumeration fix for the missing AOT generics, logo, import hook, gate) and `Assembly-CSharp.dll` | `patches/dll/` (client `ios`) | programs, checked byte for byte |
| asset bundles | `patches/assetbundle/` (target `ios`) | edit files for the objects that can be read as text; the converted Global art ships as installer data |
| the folder chooser | `patches/ios/picker/bbpick.c` | C source of `libbbpick.dylib`, built with clang for arm64 iOS 12 (`-ffreestanding -fno-builtin`, no includes needed) and linked with `ld64.lld -dylib -undefined dynamic_lookup -install_name @rpath/libbbpick.dylib`; `add_dylib.py <exe in> <exe out> @rpath/libbbpick.dylib` adds the `LC_LOAD_DYLIB` to the app's executable (a separate process on purpose: lief next to UnityPy crashes) |
| the server address in the two Mach-O files, the IPA as a whole | `installer/iparecipe.py`, `installer/urlfix.py` | programs; the IPA is a per-entry recipe against the player's IPA |
| the two native stubs in `UnityFramework` | `patches/native/003_ios_unityframework.nativepatch` | edit file (target `ios`): `UnityTlsProvider.ValidateCertificate` and `hive.ResultAPI.isSuccess` return true. Checked: applied to the file in your CN IPA, the result differs from the shipped file only in the SDK host string (21 bytes) that the installer writes |

## What the IPA recipe changes, apart from the layers above

Compared with your own CN IPA (`com.tiancity.blackbeacon.ap` 1.2.230), the built app has these differences. The list was produced from the two IPAs entry by entry.

| entry | change | where it comes from |
|---|---|---|
| `Info.plist` | `CFBundleDevelopmentRegion` `zh_CN` -> `en`; `CFBundleLocalizations` `['zh_CN']` -> `['en']`; `CFBundleDisplayName` is `Black Beacon`; the three usage texts (photo library, push notifications, tracking) are English; `UIFileSharingEnabled` and `LSSupportsOpeningDocumentsInPlace` are true (the Files app shows the app's Documents folder: the folder chooser and the update copy use it); `CFBundleIcons` and `CFBundleIcons~ipad` name the icon files without `CFBundleIconName` and add `AppIcon83.5x83.5` | the IPA recipe (installer/iparecipe.py) |
| `ProductName` (the launcher) | one `LC_LOAD_DYLIB` for `@rpath/libbbpick.dylib` and the SDK host string | `patches/ios/picker/add_dylib.py`, `installer/urlfix.py` |
| `Frameworks/libbbpick.dylib` (new) | the folder chooser | `patches/ios/picker/bbpick.c` |
| `Frameworks/UnityFramework.framework/UnityFramework` | the two stubs and the SDK host string | `patches/native/003`, `installer/urlfix.py` |
| `AppIcon*.png` | the app icons (two new sizes, two replaced) | the installer's own art (installer/assets/) |
| `Data/resources.assets` | the list of the app's own inline asset bundles, for the Global content | installer data |
| `Data/Raw/assetbundles/*.ab` | 1,459 bundles replaced, 1,723 removed, 3 added: the Global content converted for iOS | installer data (the objects that can be read as text are in `patches/assetbundle/`) |

HybridCLR cannot run `DllImport` code on iOS, which is why the picker is a native library that the game's updater talks to through small files, not a call.
