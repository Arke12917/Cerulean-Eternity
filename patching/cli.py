# The command line of the patch tools. Run it from the repository folder: `python -m patching.cli <command> ...`.
#   decompile: prints the Lua source of one chunk of a pack, as it is after the patches already written.
#   make: turns an edited copy of that source into an edit file.
#   apply: applies every edit file of a folder to a pack and writes the patched pack.
#   compare: lists the chunks in which two packs differ, and whether the difference is in their instructions.
#   bundle-make, bundle-apply, bundle-compare: the same for the objects inside one AssetBundle (patching/bundleedit.py).
#   native-make, native-apply: the bytes changed in a native library (patching/nativepatch.py).
#   index-make: writes the file of rows that turns the asset index tables of one luaconfig pack into those of another.
# The source that `decompile` prints is what a new patch is written against.
# Every command needs the player's own pack file and its RC4 key.
# installer/luakey.py finds the key in the player's own game files.
# See patching/README.md for the whole way, from the original files to a patch the installer carries.
from typing import List, Optional
import argparse
import hashlib
import os
import sys

from patching import apkdiff, asset_index, bundleedit, edits, nativepatch, runner, smalipatch, verify
from patching.toolchain import Toolchain, ToolchainError

# The installer's modules are flat files, not a package.
# Its folder is put on the import path to read and write packs with packfile.py.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "installer"))
import packfile  # noqa: E402


# The command-line arguments every command shares.
# They are the pack, its key, the folder of patches already written and the client the pack is for.
def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--pack", required=True, help="the player's own pack file (a luagame .ab)")
    parser.add_argument("--key", required=True, help="the pack's RC4 key file (made by installer/luakey.py)")
    parser.add_argument("--target", required=True, choices=edits.TARGETS, help="the client the pack belongs to")
    parser.add_argument("--patches", default="patches/lua", help="the folder of edit files (default patches/lua)")
    parser.add_argument("--pack-name", default=edits.DEFAULT_PACK, help="the kind of pack: luagame (default), luabehavior or luaconfig")


# The parser of the three commands.
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m patching.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    decompile = commands.add_parser("decompile", help="print one chunk's source after the patches below --upto")
    _add_common(decompile)
    decompile.add_argument("--chunk", required=True, help="the chunk's name in the pack")
    decompile.add_argument("--upto", type=int, default=None, help="apply only the patches with a lower number (default: all)")
    make = commands.add_parser("make", help="write an edit file from an edited copy of a chunk's source")
    _add_common(make)
    make.add_argument("--chunk", required=True, help="the chunk's name in the pack")
    make.add_argument("--edited", required=True, help="the file with the edited source (start from `decompile` output)")
    make.add_argument("--number", type=int, required=True, help="the patch's number; the source is taken after the patches below it")
    make.add_argument("--title", required=True, help="the patch's one-line title")
    make.add_argument("--out", required=True, help="the edit file to write")
    apply = commands.add_parser("apply", help="apply the edit files and write the patched pack")
    _add_common(apply)
    apply.add_argument("--out", required=True, help="the patched pack file to write")
    compare = commands.add_parser("compare", help="compare two packs chunk by chunk")
    compare.add_argument("--pack", required=True, help="the first pack, for example the one `apply` wrote")
    compare.add_argument("--other", required=True, help="the pack to compare it with")
    compare.add_argument("--key", required=True, help="the RC4 key file of both packs")
    index = commands.add_parser("index-make", help="write the file of asset index rows that turns --pack's two index tables into --other's")
    index.add_argument("--pack", required=True, help="the original luaconfig pack")
    index.add_argument("--other", required=True, help="the luaconfig pack whose index tables are wanted")
    index.add_argument("--key", required=True, help="the RC4 key file of both packs")
    index.add_argument("--out", required=True, help="the file of rows to write (asset_index_<client>.luaindex)")
    bmake = commands.add_parser("bundle-make", help="write an edit file from an original bundle and a patched one")
    bmake.add_argument("--old", required=True, help="the original bundle file")
    bmake.add_argument("--new", required=True, help="the patched bundle file")
    bmake.add_argument("--name", required=True, help="the bundle's file name, as the game knows it")
    bmake.add_argument("--targets", nargs="+", default=list(edits.TARGETS), choices=edits.TARGETS, help="the clients the changes are for")
    bmake.add_argument("--donor", help="the player's copy of another build of the bundle: text that it holds is written as `text-copy`, not stored")
    bmake.add_argument("--number", type=int, required=True)
    bmake.add_argument("--title", required=True)
    bmake.add_argument("--out", required=True)
    bapply = commands.add_parser("bundle-apply", help="apply the bundle edit files to an original bundle and write the result")
    bapply.add_argument("--bundle", required=True, help="the original bundle file")
    bapply.add_argument("--name", required=True, help="the bundle's file name, as the game knows it")
    bapply.add_argument("--target", required=True, choices=edits.TARGETS)
    bapply.add_argument("--patches", required=True, help="the folder of .abpatch files")
    bapply.add_argument("--donor", help="the player's copy of another build of the bundle, for `text-copy` edits")
    bapply.add_argument("--out", required=True)
    bcompare = commands.add_parser("bundle-compare", help="compare the objects of two bundles")
    bcompare.add_argument("--pack", required=True)
    bcompare.add_argument("--other", required=True)
    nmake = commands.add_parser("native-make", help="write an edit file from an original library and a patched one (the same length)")
    nmake.add_argument("--old", required=True)
    nmake.add_argument("--new", required=True)
    nmake.add_argument("--file", required=True, help="the library's path inside the APK")
    nmake.add_argument("--targets", nargs="+", default=list(edits.TARGETS), choices=edits.TARGETS)
    nmake.add_argument("--number", type=int, required=True)
    nmake.add_argument("--title", required=True)
    nmake.add_argument("--out", required=True)
    napply = commands.add_parser("native-apply", help="apply the native edit files to an original library")
    napply.add_argument("--lib", required=True, help="the original library file")
    napply.add_argument("--file", required=True, help="the library's path inside the APK")
    napply.add_argument("--target", required=True, choices=edits.TARGETS)
    napply.add_argument("--patches", required=True, help="the folder of .nativepatch files")
    napply.add_argument("--out", required=True)
    sapply = commands.add_parser("smali-apply", help="apply the smali edit files to a dex file (needs baksmali and smali on the path)")
    sapply.add_argument("--dex", required=True, help="the original dex file")
    sapply.add_argument("--name", required=True, help="the dex file's name inside the APK, e.g. classes4.dex")
    sapply.add_argument("--target", required=True, choices=edits.TARGETS)
    sapply.add_argument("--patches", required=True, help="the folder of .smalipatch files")
    sapply.add_argument("--out", required=True)
    amake = commands.add_parser("apk-make", help="write an .apkdiff edit file from an original app and a built app (needs aapt2)")
    amake.add_argument("--base", required=True, help="the original APK")
    amake.add_argument("--built", required=True, help="the built APK")
    amake.add_argument("--rename", help="'old.package -> new.package': the package name the build changed")
    amake.add_argument("--number", type=int, required=True)
    amake.add_argument("--title", required=True)
    amake.add_argument("--target", required=True, choices=edits.TARGETS)
    amake.add_argument("--out", required=True)
    acheck = commands.add_parser("apk-check", help="check that an .apkdiff edit file lists every difference of the built app (needs aapt2)")
    acheck.add_argument("--base", required=True, help="the original APK")
    acheck.add_argument("--built", required=True, help="the built APK")
    acheck.add_argument("--patch", required=True, help="the .apkdiff file")
    return parser


# The pack at `args.pack`, opened with the key in `args.key`.
def _open_pack(args: argparse.Namespace) -> "packfile.Pack":
    with open(args.key, "rb") as handle:
        return packfile.Pack(args.pack, handle.read())


# The edit files of `args.patches` that come before the number `upto` (all of them when it is None).
def _patches_below(args: argparse.Namespace, upto: Optional[int]) -> List[edits.PatchFile]:
    found = runner.load_folder(args.patches) if os.path.isdir(args.patches) else []
    return [patch for patch in found if upto is None or patch.number < upto]


# The decompiler fixes of the patch folder `args.patches` (none when it has no fixes file).
def _fixes(args: argparse.Namespace) -> runner.Fixes:
    return runner.load_fixes(args.patches) if os.path.isdir(args.patches) else {}


# The source of the chunk `args.chunk` after the patches below `upto`: what a patch with that number is written against.
def _current_source(args: argparse.Namespace, pack: "packfile.Pack", tools: Toolchain, upto: Optional[int]) -> str:
    fixes = _fixes(args)
    chunks, _done = runner.apply_patches(pack.chunks, _patches_below(args, upto), args.target, args.pack_name, tools, fixes)
    bodies = dict(chunks)
    if args.chunk not in bodies:
        raise edits.EditError(f"the pack has no chunk {args.chunk!r}")
    return runner.decompile(tools, bodies[args.chunk], args.chunk, fixes)


# The `decompile` command: prints the chunk's source.
def _cmd_decompile(args: argparse.Namespace) -> int:
    sys.stdout.write(_current_source(args, _open_pack(args), Toolchain.find(), args.upto))
    return 0


# The `make` command: writes the edit file that turns the chunk's source into the edited file.
def _cmd_make(args: argparse.Namespace) -> int:
    tools = Toolchain.find()
    old = _current_source(args, _open_pack(args), tools, args.number)
    with open(args.edited, "r", encoding="utf-8") as handle:
        new = handle.read()
    hunks = edits.make_hunks(old, new)
    patch = edits.PatchFile(args.number, args.title, args.pack_name, ["What this patch does, why, and the root cause: write it here."],
                            [edits.ChunkEdit(args.chunk, (args.target,), hunks)])
    with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(edits.render(patch))
    print(f"wrote {args.out}: {len(hunks)} hunk(s) for {args.chunk}; fill in the comment and the targets before you commit it")
    return 0


# One line that says what a step of `apply` did, and flags a patch that touched more than a function's worth of the chunk.
def _describe(step: runner.Applied) -> str:
    if step.isolation is None:
        return f"patch {step.patch:>4}  {step.chunk}  chunk " + ("added" if step.md5 else "removed")
    note = "" if step.isolation.aligned() else "  (functions added or removed: positions shifted)"
    return (f"patch {step.patch:>4}  {step.chunk}  {step.hunks} hunk(s), {len(step.isolation.changed)} of "
            f"{step.isolation.new_total} functions changed, md5 {step.md5}{note}")


# The `apply` command: applies the patches and writes the pack.
def _cmd_apply(args: argparse.Namespace) -> int:
    tools = Toolchain.find()
    pack = _open_pack(args)
    chunks, done = runner.apply_patches(pack.chunks, _patches_below(args, None), args.target, args.pack_name, tools, _fixes(args))
    for step in done:
        print(_describe(step))
    rows_file = asset_index.delta_path(args.patches, args.target)
    if os.path.isfile(rows_file):
        with open(rows_file, "r", encoding="utf-8") as handle:
            chunks = asset_index.apply_file(chunks, handle.read(), tools)
        print(f"asset index rows applied from {os.path.basename(rows_file)}")
    data = pack.build(chunks, args.out, pack.tail)
    print(f"wrote {args.out}: {len(done)} step(s), {len(data)} bytes, md5 {hashlib.md5(data).hexdigest().upper()}")
    return 0


# The `compare` command: for each chunk that is not byte for byte the same in the two packs, says whether its instructions are the same too.
# A data table that runs to equal values counts apart too (it needs a Lua 5.4 interpreter).
# Debug information (names, line numbers) is removed first, so a chunk built from other source text but with the same code counts as the same.
def _cmd_compare(args: argparse.Namespace) -> int:
    tools = Toolchain.find()
    with open(args.key, "rb") as handle:
        key = handle.read()
    first, second = dict(packfile.Pack(args.pack, key).chunks), dict(packfile.Pack(args.other, key).chunks)
    same_bytes, same_code, same_source, same_values, different, missing = 0, 0, 0, 0, [], []
    for name in sorted(set(first) | set(second)):
        if name not in first or name not in second:
            missing.append(name)
        elif first[name] == second[name]:
            same_bytes += 1
        elif tools.strip(first[name]) == tools.strip(second[name]):
            same_code += 1
        elif verify.compare(tools.listing(tools.strip(first[name])), tools.listing(tools.strip(second[name]))).changed:
            # The instructions differ. A chunk that the decompiler reads back as the same source is counted apart from one that it does not.
            if tools.decompile(tools.strip(first[name])) == tools.decompile(tools.strip(second[name])):
                same_source += 1
            elif tools.same_values(first[name], second[name]):
                same_values += 1
            else:
                different.append(name)
        else:
            same_code += 1
    print(f"{same_bytes} chunks identical, {same_code} with the same instructions, {same_source} with other instructions but the same decompiled "
          f"source, {same_values} that return equal values when run, {len(different)} different, {len(missing)} in only one pack")
    for name in different:
        print(f"  different: {name}")
    for name in missing:
        print(f"  in only one pack: {name}")
    return 0 if not different and not missing else 2


# The `index-make` command: writes the rows that differ between the asset index tables of two packs.
def _cmd_index_make(args: argparse.Namespace) -> int:
    tools = Toolchain.find()
    with open(args.key, "rb") as handle:
        key = handle.read()
    comment = ["Asset index rows of one client: the rows its build changes in the two index tables of the luaconfig pack.",
               "A changed row has a - line and then a + line. See patching/asset_index.py."]
    text = asset_index.make_file(packfile.Pack(args.pack, key).chunks, packfile.Pack(args.other, key).chunks, tools, comment)
    with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    print(f"wrote {args.out}: {sum(1 for line in text.splitlines() if line[:1] in ('-', '+'))} row line(s)")
    return 0


# The key that decrypts the game's own bundles (UnityCN).
UNITYCN_KEY = bytes.fromhex("5f6c4e3f3a3f233f3f3f3f663f1a3f3f")


# A bundle file opened with UnityPy.
def _open_bundle(path: str):
    import UnityPy
    if not os.path.isfile(path):
        raise edits.EditError(f"there is no bundle file {path}")
    UnityPy.set_assetbundle_decrypt_key(UNITYCN_KEY)
    return UnityPy.load(path)


# The `bundle-make` command: writes the edit file for the changes between two bundles.
def _cmd_bundle_make(args: argparse.Namespace) -> int:
    old, new = _open_bundle(args.old), _open_bundle(args.new)
    donor = _open_bundle(args.donor) if args.donor else None
    edit = bundleedit.make_bundle(args.name, tuple(args.targets), old, new, donor)
    patch = bundleedit.BundlePatch(args.number, args.title, ["What this patch does, why, and the root cause: write it here."], [edit])
    with open(args.out, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as handle:
        handle.write(bundleedit.render(patch))
    binary = bundleedit.binary_changes(old, new)
    print(f"wrote {args.out}: {len(edit.objects)} object(s)" + (f"; {len(binary)} object(s) cannot be written as text: {binary[:5]}" if binary else ""))
    return 0


# The `bundle-apply` command: applies every .abpatch of a folder that names the bundle and the client, in the order of their numbers.
def _cmd_bundle_apply(args: argparse.Namespace) -> int:
    env = _open_bundle(args.bundle)
    donor = _open_bundle(args.donor) if args.donor else None
    patches = []
    for entry in sorted(os.listdir(args.patches)):
        if entry.endswith(bundleedit.EXTENSION):
            with open(os.path.join(args.patches, entry), "r", encoding="utf-8", errors="surrogateescape", newline="") as handle:
                patches.append(bundleedit.parse(handle.read()))
    done = 0
    for patch in sorted(patches, key=lambda item: item.number):
        for edit in patch.bundles:
            if edit.bundle == args.name and args.target in edit.targets:
                done += bundleedit.apply_bundle(env, edit, donor)
    with open(args.out, "wb") as handle:
        handle.write(env.file.save())
    print(f"wrote {args.out}: {done} object edit(s)")
    return 0


# The `bundle-compare` command: says how many objects of the two bundles are the same, and lists those that differ.
def _cmd_bundle_compare(args: argparse.Namespace) -> int:
    same, different = bundleedit.compare_envs(_open_bundle(args.pack), _open_bundle(args.other))
    print(f"{same} objects the same, {len(different)} different")
    for path_id in different[:20]:
        print(f"  different: {path_id}")
    return 0 if not different else 2


# The `native-make` command.
def _cmd_native_make(args: argparse.Namespace) -> int:
    with open(args.old, "rb") as handle:
        old = handle.read()
    with open(args.new, "rb") as handle:
        new = handle.read()
    changes = nativepatch.make(old, new)
    patch = nativepatch.NativePatch(args.number, args.title, ["What this patch does, why, and the code it changes: write it here."],
                                    [nativepatch.LibraryEdit(args.file, tuple(args.targets), changes)])
    with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(nativepatch.render(patch))
    print(f"wrote {args.out}: {len(changes)} change(s)")
    return 0


# The `native-apply` command: applies the changes of every .nativepatch of the folder that names the file and the client.
def _cmd_native_apply(args: argparse.Namespace) -> int:
    with open(args.lib, "rb") as handle:
        data = handle.read()
    patches = []
    for entry in sorted(os.listdir(args.patches)):
        if entry.endswith(nativepatch.EXTENSION):
            with open(os.path.join(args.patches, entry), "r", encoding="utf-8") as handle:
                patches.append(nativepatch.parse(handle.read()))
    count = 0
    for patch in sorted(patches, key=lambda item: item.number):
        for library in patch.libraries:
            if library.file == args.file and args.target in library.targets:
                data = nativepatch.apply(data, library.changes, args.file)
                count += len(library.changes)
    with open(args.out, "wb") as handle:
        handle.write(data)
    print(f"wrote {args.out}: {count} change(s), md5 {hashlib.md5(data).hexdigest().upper()}")
    return 0


# The `smali-apply` command: applies the method replacements of every .smalipatch of the folder that names the dex file and the client.
def _cmd_smali_apply(args: argparse.Namespace) -> int:
    chosen = smalipatch.DexEdit(args.name, (args.target,), [])
    patches = []
    for entry in sorted(os.listdir(args.patches)):
        if entry.endswith(smalipatch.EXTENSION):
            with open(os.path.join(args.patches, entry), "r", encoding="utf-8") as handle:
                patches.append(smalipatch.parse(handle.read()))
    for patch in sorted(patches, key=lambda item: item.number):
        for dex in patch.dexes:
            if dex.dex == args.name and args.target in dex.targets:
                chosen.methods += dex.methods
    count = smalipatch.apply_dex(args.dex, args.out, chosen)
    print(f"wrote {args.out}: {count} method(s) replaced")
    return 0


# The `apk-make` command: writes the differences between two apps as an edit file.
def _cmd_apk_make(args: argparse.Namespace) -> int:
    rename = tuple(part.strip() for part in args.rename.split("->")) if args.rename else None
    patch = apkdiff.ApkDiff(args.number, args.title, [], (args.target,), rename)
    patch.sections = apkdiff.differences(args.base, args.built, rename)
    with open(args.out, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as handle:
        handle.write(apkdiff.render(patch))
    print(f"wrote {args.out}: " + ", ".join(f"{name} +{len(part.added)} -{len(part.removed)} ~{len(part.changed)}" for name, part in patch.sections.items()))
    return 0


# The `apk-check` command: lists what the edit file leaves out or lists wrongly; exit code 1 when there is anything.
def _cmd_apk_check(args: argparse.Namespace) -> int:
    with open(args.patch, "r", encoding="utf-8", errors="surrogateescape") as handle:
        problems = apkdiff.check(apkdiff.parse(handle.read()), args.base, args.built)
    for problem in problems:
        print(problem)
    print("the file describes the built app completely" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


# Runs the command in `argv` (the process's arguments when None); returns the exit code. A bad edit or a missing tool prints its message and returns 1.
def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {"decompile": _cmd_decompile, "make": _cmd_make, "apply": _cmd_apply, "compare": _cmd_compare, "index-make": _cmd_index_make,
                "smali-apply": _cmd_smali_apply, "native-make": _cmd_native_make, "native-apply": _cmd_native_apply,
                "bundle-make": _cmd_bundle_make, "bundle-apply": _cmd_bundle_apply, "bundle-compare": _cmd_bundle_compare,
                "apk-make": _cmd_apk_make, "apk-check": _cmd_apk_check}
    try:
        return handlers[args.command](args)
    except (edits.EditError, ToolchainError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
