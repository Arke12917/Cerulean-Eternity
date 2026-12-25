# The in-game updater for the PC game, as a program the Monolith launcher runs.
# The launcher starts it with the embedded Python of the PC kit; it needs nothing but this installer folder's updater modules and pycryptodome.
# Two commands, both printing lines of the form "KEY value" that the launcher reads, and exiting 0 on success:
#   check  downloads the signed index, verifies it and says whether any tracked file is behind: "STATUS current" or "STATUS update <latest> <megabytes>", then "NOTES <text>".
#   apply  does the same check and then brings the files up to date: "PROGRESS <fraction> <text>" lines, then "STATUS done".
# Every update is mandatory, so the launcher offers no "later"; it either applies the update or does not start the game.
# The game folder is the one that holds the game's bundles (BBWinHost_Data/StreamingAssets/assetbundles); the PC game has no record files and no import folder.
from typing import List
import argparse
import os
import subprocess
import sys
import urllib.request

# The kit's embedded Python switches off the rule that puts the script's own folder on the import path (its python312._pth file), so the updater modules
# that sit next to this script are found only when the folder is added by hand.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import updapply  # noqa: E402
import updrelease  # noqa: E402
import updsign  # noqa: E402

# The public keys the index signature is checked against, as hex: two slots so the key can be rotated without shipping a new launcher.
# The first is the release key (its private half is kept outside every repository and is needed for every update); an empty slot is skipped.
PUBLIC_KEY_A = "dc3e8b38189733944d6540375ab9a742a273e2563fb93849b497e14ccd4398a8"
PUBLIC_KEY_B = ""

# The folder of the release assets that holds the index of each target; the index's file name is "index_<target>.txt" and its signature "index_<target>.sig".
INDEX_BASE = "https://github.com/Arke12917/Cerulean-Eternity/releases/download/updates/"
# This updater's target name, the third part of the index's file name.
TARGET = "pc"
# Seconds a request may wait for the server; the index is small and a step is read in chunks, so this only trips on a dead connection.
TIMEOUT_SECONDS = 30
# Seconds curl may take in all for one step; the steps are some megabytes, so two minutes covers a slow line.
CURL_SECONDS = 120
# The name sent as the User-Agent, because GitHub's downloads can refuse a request that has none.
USER_AGENT = "CeruleanEternity-Updater"
# Bytes in a megabyte, for the size the launcher shows.
BYTES_PER_MEGABYTE = 1048576.0
# The exit codes: 0 all good, 1 a failure (network, signature or a file that is not the build the update was made for).
EXIT_OK = 0
EXIT_FAILED = 1


# The bytes of `url` fetched with curl.exe, which ships with Windows 10 and 11 and checks certificates through Windows.
# Why curl.exe at all: Python's own certificate check failed on some machines where Windows trusted GitHub (the installer's PC option has the same fallback).
def _curl(url: str) -> bytes:
    res = subprocess.run(["curl.exe", "-fsSL", "--max-time", str(CURL_SECONDS), "-A", USER_AGENT, url], capture_output=True)
    if res.returncode != 0:
        raise OSError("curl.exe could not download %s: %s" % (url, res.stderr.decode("utf-8", "replace").strip()))
    return res.stdout


# The bytes of `url`, from Python first and from curl.exe when the connection or its certificate fails; raises OSError when both fail.
def fetch_url(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read()
    except OSError:
        return _curl(url)


# The bytes of the first of `urls` that can be downloaded; raises OSError naming the last failure when none can.
def fetch_first(urls: List[str]) -> bytes:
    last: Exception = OSError("the index lists no address for this step")
    for url in urls:
        try:
            return fetch_url(url)
        except OSError as e:
            last = e
    raise OSError("none of the update addresses worked: %s" % last)


# The signed index at `base`, verified against `keys`; raises ValueError when the signature does not match, OSError when it cannot be downloaded.
def load_index(base: str, keys: List[bytes]) -> updrelease.Index:
    name = "index_%s" % TARGET
    data = fetch_url(base + name + ".txt")
    signature = fetch_url(base + name + ".sig")
    if not updsign.verify(keys, data, signature):
        raise ValueError("the update list is not signed by the Cerulean Eternity key")
    return updrelease.read_index(data)


# The arguments of the command line: the command, the game folder, and the overrides the tests use (the index address and a key).
def parse_arguments(argv: List[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Cerulean Eternity update check and apply for the PC game")
    p.add_argument("command", choices=["check", "apply"])
    p.add_argument("--game-dir", required=True, help="the folder that holds the game's .ab bundles")
    p.add_argument("--base", default=INDEX_BASE, help="the address the index and its signature are under")
    p.add_argument("--key", action="append", default=[], help="a public key in hex; replaces the built-in keys")
    return p.parse_args(argv)


# The public keys to check against: the --key values when given, else the built-in slots that are not empty.
def keys_from(args: argparse.Namespace) -> List[bytes]:
    hexes = args.key or [k for k in (PUBLIC_KEY_A, PUBLIC_KEY_B) if k]
    return [bytes.fromhex(k) for k in hexes]


# Prints one line the launcher reads; flushed at once because the launcher shows progress while the program runs.
def say(key: str, value: str) -> None:
    print("%s %s" % (key, value), flush=True)


# Says whether the game is behind the index, with the size of the steps that would be downloaded and the release notes.
def report_check(index: updrelease.Index, assessment: updapply.Assessment) -> None:
    if not updapply.pending(assessment):
        say("STATUS", "current")
        return
    needed = sum(index.steps[n - 1].size for n in updapply.step_numbers(assessment.tasks))
    say("STATUS", "update %s %.1f" % (index.latest, needed / BYTES_PER_MEGABYTE))
    say("NOTES", index.notes.replace("\n", " "))


# Runs the command line `argv`; returns the exit code.
def main(argv: List[str]) -> int:
    args = parse_arguments(argv)
    keys = keys_from(args)
    if not keys:
        say("ERROR", "no update key is built in")
        return EXIT_FAILED
    try:
        index = load_index(args.base, keys)
        if args.command == "check":
            report_check(index, updapply.assess(index, args.game_dir, [], ""))
        else:
            updapply.update(index, args.game_dir, fetch_first, [], "", lambda text, fraction: say("PROGRESS", "%.2f %s" % (fraction, text)))
            say("STATUS", "done")
        return EXIT_OK
    except (OSError, ValueError) as e:
        say("ERROR", str(e))
        return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
