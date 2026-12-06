# The Android app (APK) patches

The installer builds the patched APK from **your own** original APK (or XAPK). What changes in it, and where each change is written down:

| change | where it is described | form |
|---|---|---|
| Java code: XIGNCode3 anti-cheat off, Bugly native monitor off (Global) | `patches/smali/` | edit files, checked by disassembly |
| native libraries: `libil2cpp.so`, `libuwa.so` (Global and CN) | `patches/native/` | edit files, checked by md5 |
| game code: `Assembly-CSharp.dll` / `GameUpdate.dll` (version label, import hook, logo, movie gate, hive login, scene light) | `patches/dll/` | programs, checked byte for byte |
| the folder chooser (D14) | `patches/apk/picker/BBPicker.java` | the Java source; it is compiled with `javac --release 8` and D8 (`--min-api 26`) into one extra dex that the APK gets, and `BBPicker.start(activity)` is called from the main activity's `onCreate` (Global: `com.hive.HiveUnityPlayerActivity`; CN: `com.mingzhou.tsisdk_bridge.SDKUnityActivity`) |
| the merged APK, the manifest, the server address, the signature | `installer/apkbuild.py`, `installer/axmledit.py`, `installer/urlfix.py`, `installer/addressfix.py`, `installer/apksign.py` | programs: the splits of the XAPK are merged into one APK, `requiredSplitTypes` is dropped from the manifest, the server address is written in, and the result is signed with the player's own key |
| the CN app as a whole: package name, trust of your own server, All files access | `patches/apk/001_cn_rebuild.apkdiff` | a list of the differences between your CN app and the built one, as the phone reads them (decoded manifest, resource table, file list). `python -m patching.cli apk-check --base <your CN APK> --built <the built APK> --patch patches/apk/001_cn_rebuild.apkdiff` (needs `aapt2`) proves the list is complete. The installer still applies the changes as a per-file delta against your CN APK (`installer/ziprecipe.py`, in `payload_cn.bbp`); the list is the readable record of what that delta does, and every changed file in it points to the pack that describes its content |

Checked on Global: `002_global_app.apkdiff` is complete against the base APK the installer builds (before the splits are merged): All files access, the folder chooser dex and the removal of the Play stamp; the dex files are described by `patches/smali/`.

Checked on CN: the list in `001_cn_rebuild.apkdiff` is complete against the app the installer builds (`apk-check` finds no difference the list leaves out, and none listed that is not there). The code of that app is described by `patches/smali/004`, the libraries by `patches/native/`, the two asset bundles by `patches/dll/`; what stays outside the readable files is the app icon art and the server certificate/address, which the installer writes from your own choices.

Checked on Global: the `classes4.dex` made from the original by `patches/smali/` disassembles to exactly the smali of the shipped one, and the two libraries made by `patches/native/` have the md5 of the shipped ones. On CN the two libraries match; the rest is the delta above.

The first install of a build needs the original app uninstalled, because Android refuses an update that is signed with another key.
