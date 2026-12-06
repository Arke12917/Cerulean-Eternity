# The smali patches (the Android app's Java code)

A smali patch replaces the body of one method in a `.dex` file of the APK, or (`insert`) puts lines into a method after one of its instructions. `patching/smalipatch.py` disassembles the dex with `baksmali`, replaces the methods named by their exact `.method` line, and assembles it again with `smali`. Both tools must be on the path.

```
python -m patching.cli smali-apply --dex classes4.dex --name classes4.dex --target global --patches patches/smali --out classes4.patched.dex
```

| file | what | client |
|---|---|---|
| `001_xigncode_off.smalipatch` | both `XigncodeClient.initialize` overloads return 0: the anti-cheat scanner never starts (D1) | Global |
| `002_bugly_native_monitor.smalipatch` | `NativeCrashHandler.startNativeMonitor` does nothing: no signal handler, no sampler thread that kills the game on Android 16 (D5) | Global |
| `003_folder_chooser_hook_global.smalipatch` | `BBPicker.start(activity)` is called from the main activity's `onCreate` (D14); the picker itself is `patches/apk/picker/BBPicker.java` | Global |
| `004_folder_chooser_hook_cn.smalipatch` | the same call in CN's `SDKUnityActivity` | CN (after the CN rebuild) |

Checked: applied to the original `classes4.dex` of the Global APK, the result disassembles to exactly the same smali as the `classes4.dex` of the build the project ships (all classes, not only the patched ones). The dex files are not byte for byte the same (the checksum in the header differs), because the project's own build assembled the class tree with another version of the tools; the program they describe is the same.

Patches 3 and 4 were checked the same way: applied to the dex without the hook, the result disassembles to exactly the shipped dex with the hook (Global: the original `classes2.dex`; CN: the `classes.dex` of the rebuilt CN APK).

The rest of the CN APK is not patched this way: it is rebuilt as a whole (another game SDK, another manifest and resources), which is described in `patches/apk/`.
