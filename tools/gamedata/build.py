# Builds the game data files the server reads (gate/data/ and the static gate/*.json tables) from the player's own client.
# None of that data is in this repository: it is the game's own config, so each file is made here from the tables the player already has.
# Step 1, once per client: `python build.py extract <assets folder> <key>` writes the client's config tables to a working folder.
# Step 2: `python build.py build <working folder>` runs every builder and writes its files into gate/.
# `python build.py status` lists every file and whether a builder makes it. `python build.py verify <folder>` compares built files with another set.
# A builder is a Lua script (tools/gamedata/lua/) or a Python module (tools/gamedata/builders/), run with the working folder as its input.
# Needs UnityPy (the installer's requirements) and a Lua 5.4 interpreter on the path (lua5.4, lua54 or lua, or the BEACON_LUA variable).
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

# The folder of this file, where the Lua builders and the Python builders are.
HERE = os.path.dirname(os.path.abspath(__file__))
# The root of the repository.
ROOT = os.path.dirname(os.path.dirname(HERE))
# The folder the builders write into by default: the server reads its data from here.
GATE = os.path.join(ROOT, "gate")
# The folder of the Lua builders.
LUA_DIR = os.path.join(HERE, "lua")
# The environment variable that names the Lua 5.4 interpreter, when it is not on the path under one of LUA_NAMES.
LUA_ENV = "BEACON_LUA"
# The names a Lua 5.4 interpreter goes by on a path (Debian and Ubuntu call it lua5.4).
LUA_NAMES = ("lua5.4", "lua54", "lua")
# The shops of the exchange store builder: the friendship store, the fate store, the starwish exchange and the others the game has.
EXCHANGE_SHOPS = (1001, 1002, 1003, 1004, 1005, 1006, 1007)
# The environment variable through which a builder is told where the CN client's config is, to merge in what only the CN client has.
# That is the retrieval banners of a backported character.
CN_CONFIG_ENV = "CN_DIR"
# The subfolder of the working folder that holds the CN client's config, written by `extract --cn-assets`.
CN_FOLDER = "cn"


# One Lua builder: the script, the files it writes (relative to gate/), and how it is run.
# `style` is "out" when the script takes the output path itself, "stdout" when it prints the file, "cwd" when it prints the file and reads the
# config relative to the working folder, and "shops" for the exchange store script that takes an output folder and shop ids.
class LuaBuilder(NamedTuple):
    script: str
    outputs: Tuple[str, ...]
    style: str


# Every Lua builder, in the order they are run.
LUA_BUILDERS: Tuple[LuaBuilder, ...] = (
    LuaBuilder("gen_achievements", ("data/achievements.json",), "out"),
    LuaBuilder("gen_assist", ("data/assist_pool.json",), "out"),
    LuaBuilder("gen_battle_pass_json", ("data/battle_pass.json",), "stdout"),
    LuaBuilder("gen_combine_links", ("data/item_combine_links.json",), "out"),
    LuaBuilder("gen_exchange_shop", tuple("data/exchange_shop_%d_goods.json" % shop for shop in EXCHANGE_SHOPS), "shops"),
    LuaBuilder("gen_experience", ("data/experience_tasks.json",), "out"),
    LuaBuilder("gen_forsaken", ("data/forsaken_eternity.json",), "out"),
    LuaBuilder("gen_minesweeper", ("data/minesweeper.json",), "out"),
    LuaBuilder("gen_node_awards", ("data/chapter_node_awards.json",), "out"),
    LuaBuilder("gen_point_fight_cost", ("data/point_fight_cost.json",), "stdout"),
    LuaBuilder("gen_point_reborn", ("data/point_reborn.json",), "stdout"),
    LuaBuilder("gen_ponder", ("data/ponder_maze.json",), "out"),
    LuaBuilder("gen_probation", ("data/buddy_probation.json",), "out"),
    LuaBuilder("gen_retrieval", ("data/retrieval.json",), "out"),
    LuaBuilder("gen_seer", ("data/seer_levels.json",), "out"),
    LuaBuilder("gen_sign_in_json", ("data/sign_in.json",), "stdout"),
    LuaBuilder("gen_trial", ("data/trial_of_prophecy.json",), "out"),
    LuaBuilder("gen_weekly", ("data/weekly_multiverse.json",), "out"),
    LuaBuilder("export_buddies", ("buddy_data.json",), "cwd"),
    LuaBuilder("export_episode_box_awards", ("data/episode_box_awards.json",), "cwd"),
    LuaBuilder("export_equip_fashion", ("data/equip_fashion.json",), "cwd"),
)


# One Python builder: the module in builders/ (run as a script) and the files it writes, relative to gate/.
class PyBuilder(NamedTuple):
    module: str
    outputs: Tuple[str, ...]


# The folder of the Python builders.
PY_DIR = os.path.join(HERE, "builders")
# Every Python builder, in the order they are run.
# They run after the Lua builders because the side-story builder reads the experience tasks file the Lua builder `gen_experience` writes.
PY_BUILDERS: Tuple[PyBuilder, ...] = (
    PyBuilder("avatar_buddies", ("data/avatar_buddies.json",)),
    PyBuilder("bag_capacity", ("data/bag_capacity.json",)),
    PyBuilder("chapter_progress_tasks", ("data/chapter_progress_tasks.json",)),
    PyBuilder("choose_npcs", ("data/choose_npcs.json",)),
    PyBuilder("compendium", ("data/compendium.json",)),
    PyBuilder("episode_box_nodes", ("data/episode_box_node_groups.json",)),
    PyBuilder("gift_shop", ("data/gift_shop_awards.json",)),
    PyBuilder("hardmode", ("data/hardmode/stages.json",)),
    PyBuilder("item_use", ("data/item_use.json",)),
    PyBuilder("mail_templates", ("data/mail_templates.json",)),
    PyBuilder("material_unlock", ("data/material_unlock.json",)),
    PyBuilder("outfits", ("data/outfits.json",)),
    PyBuilder("placeholder_items", ("data/placeholder_items.json",)),
    PyBuilder("popup_nodes", ("data/popup_nodes.json",)),
    PyBuilder("skill_levels", ("data/skill_levels.json",)),
    PyBuilder("npc_kinds", ("data/npc_kinds.json",)),
    PyBuilder("prologue", ("data/prologue.json",)),
    PyBuilder("recharge", ("data/recharge_products.json",)),
    PyBuilder("recipes", ()),
    PyBuilder("scene_raw", ("data/room_events/raw/*",)),
    PyBuilder("mixed", ()),
    PyBuilder("activities", ()),
    PyBuilder("catalogs", ()),
    PyBuilder("building", ()),
    PyBuilder("tome", ()),
    PyBuilder("puzzle", ()),
    PyBuilder("skills", ()),
    PyBuilder("hubjourney", ()),
    PyBuilder("chapters", ()),
    PyBuilder("roomevents", ()),
    PyBuilder("sidestory", ("data/sidestory/stages.json",)),
    PyBuilder("storychapters", ("data/storychapters/chapters.json",)),
)


# The folder of the files that were written by hand for this server (maze answers, route tables, the protocol schema ...).
# They are not read from the client, so `build` copies them as they are; the layout below it is the layout of gate/.
AUTHORED_DIR = os.path.join(HERE, "authored")


# The files of the authored folder, as paths relative to gate/ with forward slashes.
def authored_files() -> List[str]:
    found = []
    for root, _, names in os.walk(AUTHORED_DIR):
        for name in names:
            found.append(os.path.relpath(os.path.join(root, name), AUTHORED_DIR).replace(os.sep, "/"))
    return sorted(found)


# Copies the authored files into the gate folder `gate`.
def copy_authored(gate: str) -> int:
    names = authored_files()
    for name in names:
        target = os.path.join(gate, name.replace("/", os.sep))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(AUTHORED_DIR, name.replace("/", os.sep)), target)
    return len(names)


# The path of the Lua 5.4 interpreter, or a SystemExit that says how to provide one.
def find_lua() -> str:
    named = os.environ.get(LUA_ENV)
    if named:
        return named
    for name in LUA_NAMES:
        found = shutil.which(name)
        if found:
            return found
    raise SystemExit("no Lua 5.4 interpreter found: install one or set %s" % LUA_ENV)


# Runs `command` (in `cwd` when given) and returns what it printed; a failure stops the build with the program's own message.
def run(command: Sequence[str], cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None) -> bytes:
    done = subprocess.run(list(command), cwd=cwd, env=env, capture_output=True)
    if done.returncode != 0:
        raise SystemExit("%s failed:\n%s" % (os.path.basename(command[1]) if len(command) > 1 else command[0], done.stderr.decode("utf-8", "replace")[:800]))
    return done.stdout


# Writes `data` to `path`, making the folder first.
def write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


# Runs the Lua builder `builder` over the config folder `config` and writes its files below the gate folder `gate`.
def build_lua(builder: LuaBuilder, config: str, gate: str, lua: str) -> None:
    script = os.path.join(LUA_DIR, builder.script + ".lua")
    target = os.path.join(gate, builder.outputs[0])
    os.makedirs(os.path.dirname(target), exist_ok=True)
    env = dict(os.environ)
    cn_config = os.path.join(config, CN_FOLDER)
    if os.path.isdir(cn_config):
        env[CN_CONFIG_ENV] = cn_config
    if builder.style == "out":
        run([lua, script, config, target], env=env)
    elif builder.style == "stdout":
        write(target, run([lua, script, config], env=env))
    elif builder.style == "cwd":
        write(target, run([lua, script], cwd=config, env=env))
    else:
        run([lua, script, config, os.path.dirname(target)] + [str(shop) for shop in EXCHANGE_SHOPS])


# Runs the Python builder `builder` over the config folder `config`; it writes below the folder that holds `gate`.
def build_python(builder: PyBuilder, config: str, gate: str, lua: str) -> None:
    os.makedirs(os.path.join(gate, "data"), exist_ok=True)
    env = dict(os.environ)
    env.update({"GAMEDATA_WORK": os.path.abspath(config), "GAMEDATA_ROOT": os.path.dirname(os.path.abspath(gate)), "BEACON_LUA": lua})
    run([sys.executable, os.path.join(PY_DIR, builder.module + ".py")], cwd=PY_DIR, env=env)


# The files that builders/recipes.py writes (those whose recipes cover every top-level key), as paths relative to gate/.
def recipe_outputs() -> Tuple[str, ...]:
    with open(os.path.join(PY_DIR, "recipes.json"), encoding="utf-8") as handle:
        entries = json.load(handle)
    return tuple(sorted(name for name, entry in entries.items() if set(entry["wraps"]) in ({""}, set(entry["tops"]))))


# `outputs` with a trailing "*" replaced by the expected files that start with the text before it.
def expand(outputs: Tuple[str, ...]) -> Tuple[str, ...]:
    with open(EXPECTED_LIST, encoding="utf-8") as handle:
        expected = [line.strip() for line in handle if line.strip()]
    found: List[str] = []
    for output in outputs:
        found += [name for name in expected if name.startswith(output[:-1])] if output.endswith("*") else [output]
    return tuple(found)


# The modules whose FILES table lists their output files (see module_outputs).
FILES_MODULES = ("mixed", "activities", "catalogs", "building", "tome", "puzzle", "skills", "hubjourney", "chapters", "roomevents")


# The files that a module with a FILES table writes: the quoted "....json" keys at the start of the table's lines.
def module_outputs(module: str) -> Tuple[str, ...]:
    with open(os.path.join(PY_DIR, module + ".py"), encoding="utf-8") as handle:
        source = handle.read()
    return tuple(re.findall(r'^    "([^"]+\.json)": \{', source, re.M))


# Every builder as (name, outputs, run function), in run order: the Lua ones first, then the Python ones.
def builders() -> List[Tuple[str, Tuple[str, ...], Callable[[str, str, str], None]]]:
    found = [(b.script, b.outputs, lambda c, g, l, b=b: build_lua(b, c, g, l)) for b in LUA_BUILDERS]
    return found + [(b.module, expand(b.outputs) or (module_outputs(b.module) if b.module in FILES_MODULES else recipe_outputs()), lambda c, g, l, b=b: build_python(b, c, g, l)) for b in PY_BUILDERS]


# The command `extract`: writes the client's config tables to the working folder (see clientconfig.py).
def command_extract(args: argparse.Namespace) -> None:
    import clientconfig
    chunks, raws = clientconfig.extract(args.assets, args.key, args.work)
    print("luaconfig chunks: %d, raw config files: %d" % (chunks, raws))
    if args.cn_assets:
        chunks, _ = clientconfig.extract(args.cn_assets, args.cn_key or args.key, os.path.join(args.work, CN_FOLDER), ())
        print("CN luaconfig chunks: %d" % chunks)


# The command `build`: runs the builders (all, or the ones named) over the working folder and writes the files below gate/.
def command_build(args: argparse.Namespace) -> None:
    lua = find_lua()
    if not args.only:
        print("copied %d authored files" % copy_authored(args.gate))
    for name, outputs, action in builders():
        if args.only and name not in args.only:
            continue
        action(args.work, args.gate, lua)
        print("built %s -> %s" % (name, ", ".join(outputs)))
    import overlay
    applied = [name for name in overlay.overlay_files() if overlay.apply(args.gate, name)]
    print("overlays applied: %s" % (", ".join(applied) or "none"))


# The file name that lists every data file the server needs, relative to gate/ (names only, no data).
EXPECTED_LIST = os.path.join(HERE, "expected_files.txt")


# The command `status`: lists every file the server needs and the builder that makes it, and how many have none yet.
def command_status(args: argparse.Namespace) -> None:
    made = {output: name for name, outputs, _ in builders() for output in outputs}
    made.update({name: "authored" for name in authored_files()})
    import overlay
    made.update({name: made.get(name, "-") + "+overlay" for name in overlay.overlay_files()})
    with open(EXPECTED_LIST, encoding="utf-8") as handle:
        expected = [line.strip() for line in handle if line.strip()]
    missing = [path for path in expected if path not in made]
    for path in expected:
        if path in made or args.all:
            print("%-8s %s" % (made.get(path, "-"), path))
    print("%d of %d files have a builder; %d have none yet" % (len(expected) - len(missing), len(expected), len(missing)))


# The command `verify`: compares the built files with another set (see verify.py).
def command_verify(args: argparse.Namespace) -> None:
    import verify
    sys.exit(1 if verify.compare(args.built, args.other) else 0)


# The command `overlay`: writes overlays/<file> from a file that was made by hand: what `other` has in `file` that the built file lacks (see overlay.py).
def command_overlay(args: argparse.Namespace) -> None:
    import json
    import overlay
    match = dict(item.split("=", 1) for item in args.match)
    with open(os.path.join(args.built, args.file.replace("/", os.sep)), encoding="utf-8") as handle:
        built = json.load(handle)
    with open(os.path.join(args.other, args.file.replace("/", os.sep)), encoding="utf-8") as handle:
        other = json.load(handle)
    left = overlay.difference(built, other, match)
    if left is None:
        print("nothing to add: the built file has every field")
        return
    target = os.path.join(overlay.OVERLAY_DIR, args.file.replace("/", os.sep))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8", newline=chr(10)) as handle:
        json.dump({"_comment": args.comment, "match": match, "add": left}, handle, ensure_ascii=False, indent=1)
    print("wrote", target)


# Reads the command line and runs the command.
def main() -> None:
    sys.path.insert(0, HERE)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("overlay", help="write the overlay of a file: the fields a hand-made copy has that the built file lacks")
    make.add_argument("built", help="the built gate folder")
    make.add_argument("other", help="the gate folder that has the hand-made file")
    make.add_argument("file", help="the file, as a path below gate/")
    make.add_argument("--match", action="append", default=[], help="path=field: the field that tells the rows of the list at that path apart (repeat)")
    make.add_argument("--comment", default="", help="what the overlay adds and why it cannot be read from the client")
    make.set_defaults(handler=command_overlay)
    extract = sub.add_parser("extract", help="write the client's config tables to a working folder")
    extract.add_argument("assets", help="the folder of the client's bundles (the installer's output)")
    extract.add_argument("key", help="the Lua pack key file, or the client's apk / xapk to read it from")
    extract.add_argument("work", help="the working folder to write")
    extract.add_argument("--cn-assets", help="the folder of the CN client's bundles, for the builders that merge CN-only rows")
    extract.add_argument("--cn-key", help="the CN client's Lua pack key (default: the same key as the Global client)")
    extract.set_defaults(handler=command_extract)
    build = sub.add_parser("build", help="build the data files from a working folder")
    build.add_argument("work", help="the working folder written by `extract`")
    build.add_argument("--gate", default=GATE, help="the gate folder to write into (default: this repository's gate/)")
    build.add_argument("--only", nargs="*", help="build only these builders")
    build.set_defaults(handler=command_build)
    status = sub.add_parser("status", help="list the files that have a builder (--all: every file the server needs)")
    status.add_argument("--all", action="store_true", help="also list the files that have no builder yet")
    status.set_defaults(handler=command_status)
    check = sub.add_parser("verify", help="compare built files with another set of the same files, by value")
    check.add_argument("built", help="the gate folder the build wrote")
    check.add_argument("other", help="the gate folder to compare with")
    check.set_defaults(handler=command_verify)
    args = parser.parse_args()
    args.handler(args)


if __name__ == "__main__":
    main()
