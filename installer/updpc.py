# The PC option of the update builder. The PC game does not hold the Android-form bundles: the Monolith install script repacks each one for Windows
# (scripts/bulk_repack_win64.py, function pc_form), and that repack gives the same bytes every time (checked against an installed game). So a PC
# update step must carry the repacked files, and the builder makes them from the same source files as the other targets by calling that same function.
# This module only finds that function in a Monolith checkout (or in the extracted PC kit, which has the same scripts folder) and wraps the readers.
from typing import Callable
import importlib
import os
import sys

import updrelease

# The name of the module in the Monolith scripts folder that holds the repack, and of the function in it.
REPACK_MODULE = "bulk_repack_win64"
REPACK_FUNCTION = "pc_form"
# The key that decrypts the game's bundles; the repack needs UnityPy to have it set, as the install script's workers do.
KEY_ATTRIBUTE = "KEY_BYTES"

# A function from the bytes of an Android-form bundle to the bytes of its PC form.
Transform = Callable[[bytes], bytes]


# The repack function of the Monolith scripts folder `scripts_dir`, with UnityPy's decrypt key set; raises ImportError when the folder has no such module.
def load_transform(scripts_dir: str) -> Transform:
    sys.path.insert(0, os.path.abspath(scripts_dir))
    module = importlib.import_module(REPACK_MODULE)
    import UnityPy
    UnityPy.set_assetbundle_decrypt_key(getattr(module, KEY_ATTRIBUTE))
    repack = getattr(module, REPACK_FUNCTION)
    return lambda raw: repack(raw)


# A Reader that returns the PC form of whatever `inner` reads; None stays None. The md5 `inner` checks is the Android file's, which the manifests carry.
def pc_reader(inner: updrelease.Reader, transform: Transform) -> updrelease.Reader:
    def read(name: str, want: str):
        raw = inner(name, want)
        return None if raw is None else transform(raw)
    return read
