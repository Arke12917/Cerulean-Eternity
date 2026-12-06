"""add_dylib.py <exe_in> <exe_out> <load path> -- adds one LC_LOAD_DYLIB to a thin/fat Mach-O (lief).  Separate process on purpose: importing lief inside the build_hybrid_ipa.py process
(next to UnityPy / PIL / pycryptodome) segfaults (exit 139)."""
import sys, lief
src, dst, lib = sys.argv[1:4]
fat = lief.MachO.parse(src); b = fat.at(0); b.add_library(lib); fat.write(dst)
chk = lief.MachO.parse(dst)      # keep the FatBinary alive: a temporary makes the Binary view dangle and lief segfaults
assert lib in [l.name for l in chk.at(0).libraries]
print("added", lib, "->", dst)
