# Optional last step of the iOS build: signs the unsigned hybrid IPA with the player's own Apple certificate by calling zsign.
# Without it the installer leaves the IPA unsigned.
# Sideloadly and AltStore accept an unsigned IPA because they sign with the player's Apple ID.
# The zsign tool signs every Mach-O file inside again, so the stale signatures left in the unsigned IPA do not matter.
from typing import Callable, Optional
import os
import subprocess

# zsign's compression level for the signed zip.
# The fastest one it offers, this project's own choice (the size of the signed file is not important).
ZSIGN_ZIP_LEVEL = "1"
# Characters kept from zsign's output in an error message: the end of it holds the reason, and the start is progress noise.
ERROR_TAIL = 300


# Signs `unsigned` into `signed` and returns `signed`; a failing zsign raises RuntimeError with the end of its output.
# `zsign` is the executable, and `key` and `cert` are the developer's private key and certificate (PEM).
# `profile` is the provisioning profile that names the app id and the devices.
# `bundle_id` is that app id (zsign rewrites Info.plist to it) and `progress` the log line writer.
def sign(unsigned: str, signed: str, zsign: str, key: str, cert: str, profile: str, bundle_id: Optional[str] = None,
         progress: Callable[[str], None] = print) -> str:
    cmd = [zsign, "-k", key, "-c", cert, "-m", profile]
    if bundle_id:
        cmd += ["-b", bundle_id]
    cmd += ["-z", ZSIGN_ZIP_LEVEL, "-o", signed, unsigned]
    run = subprocess.run(cmd, capture_output=True, text=True)
    if run.returncode != 0 or not os.path.exists(signed):
        raise RuntimeError("zsign failed (%d): %s" % (run.returncode, (run.stderr or run.stdout).strip()[-ERROR_TAIL:]))
    progress("IPA %s: %d bytes, signed with zsign" % (os.path.basename(signed), os.path.getsize(signed)))
    return signed
