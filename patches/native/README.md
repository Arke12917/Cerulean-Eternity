# The native library patches

A native patch changes a few bytes of a `.so` file of the Android app, at a fixed place. `patching/nativepatch.py` keeps each change as `at <offset> <old bytes> -> <new bytes>` and checks the old bytes before it writes, so an edit file for one build of the game stops on another build instead of damaging it.

```
python -m patching.cli native-apply --lib <your libil2cpp.so> --file lib/arm64-v8a/libil2cpp.so --target global --patches patches/native --out libil2cpp.patched.so
python -m patching.cli native-make --old <original .so> --new <patched .so> --file lib/arm64-v8a/libil2cpp.so --targets global --number 3 --title "..." --out patches/native/003_x.nativepatch
```

| file | what | clients | checked |
|---|---|---|---|
| `001_il2cpp_static.nativepatch` | certificate check, Hive result and guest login in `libil2cpp.so` (D7) | Global (3 changes), CN (2 changes at its own offsets) | the result's md5 equals the library the build ships, on both |
| `002_uwa_hooks.nativepatch` | the profiler's three hook entry points in `libuwa.so` (D8) | Global, CN (the same file) | md5 equal to the shipped library, on both |
| `003_ios_unityframework.nativepatch` | certificate check and Hive result in the iOS `UnityFramework` (two functions return true) | hybrid iOS | applied to the file in your CN IPA, only the SDK host string (21 bytes, written by the installer) differs from the shipped file |

The hybrid iOS build has no Android libraries; its native part is the folder chooser in `patches/ios/` and the two stubs of `003`. `native-apply --file` takes the path of the binary inside the IPA.

The Zygisk module of D2 and D6 (the same changes made in memory at each start) is retired: these files replace it.
