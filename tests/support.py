# Shared by the tests: import paths, and importing server modules with made-up game data and storage.

import importlib
import os
import sys
import types
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))    # the repository folder, where imports start
for folder in (ROOT, os.path.join(ROOT, "gate")):
    if folder not in sys.path:
        sys.path.insert(0, folder)


# Stands in for state_store, keeping profiles in a dictionary, so tests need no account files.
class ProfileStore(types.ModuleType):
    # Is a module object because the code under test imports its storage as a module.
    def __init__(self):
        super().__init__("state_store")
        self.profiles = {}    # account name -> its saved data, empty at first like a new account

    # The data of `account_id`, created empty on first use, like a new account.
    def load_profile(self, account_id):
        return self.profiles.setdefault(account_id, {})

    # Sets `fields` on the account, as the real store's function of this name does.
    def update_profile(self, account_id, **fields):
        self.load_profile(account_id).update(fields)


# Imports `module_name` with `stubs` (name -> module) in place of server modules, and its JSON files reading as `json_data`.
# Both are swapped beforehand because modules read them while being imported; afterwards the real names are restored.
def import_with(module_name, stubs, json_data=None):
    import gamedata

    sys.modules.pop(module_name, None)
    originals = {name: sys.modules.get(name) for name in stubs}
    sys.modules.update(stubs)
    hidden = _show_stubs_in_packages(stubs)
    try:
        with mock.patch.object(gamedata, "read_json", return_value=json_data):
            return importlib.import_module(module_name)
    finally:
        for name, original in originals.items():
            if original is None:
                del sys.modules[name]
            else:
                sys.modules[name] = original
        for package, leaf, original in hidden:
            if original is _ABSENT:
                delattr(package, leaf)
            else:
                setattr(package, leaf, original)


# The modules of the co-op package, which the game server's code reaches one by one.
COOP_MODULES = ("data", "enemies", "ghosts", "rooms", "synced_start", "war")


# The stubs that put `stand_in` in place of every module of the co-op package, for tests that only need one of its functions.
def coop_stubs(stand_in):
    return {f"features.coop.{name}": stand_in for name in COOP_MODULES}


# Marks a package that had no attribute of the name, because None could be a value.
_ABSENT = object()


# Sets each stub that has a dotted name as the attribute of its package, so `from core import seri` finds the stub.
# A package that already imported the real module keeps it as an attribute, which the import statement prefers to sys.modules.
# Gives what was replaced as (package, name, original), for import_with to put back.
def _show_stubs_in_packages(stubs):
    hidden = []
    for name, module in stubs.items():
        package_name, _dot, leaf = name.rpartition(".")
        package = sys.modules.get(package_name)
        if package is not None:
            hidden.append((package, leaf, getattr(package, leaf, _ABSENT)))
            setattr(package, leaf, module)
    return hidden


# Drops already imported modules, so the next import_with builds them again with its stand-ins.
# Needed for modules several tests share, which would otherwise keep what the first test gave them.
def forget(*module_names):
    for name in module_names:
        sys.modules.pop(name, None)
        package, _dot, leaf = name.rpartition(".")
        if package in sys.modules and hasattr(sys.modules[package], leaf):
            delattr(sys.modules[package], leaf)


# A stand-in server module with the given names, for import_with.
def stub(name, **members):
    module = types.ModuleType(name)
    module.__dict__.update(members)
    return module


# A stand-in gamedata module whose read_json is `read_json`, and whose data folder is `data_dir`.
# Its read_data_or_warn is the real function, run on the stand-in's names, so tests still exercise the real warning.
def stub_gamedata(read_json, data_dir="data"):
    import gamedata

    module = stub("gamedata", os=os, DATA_DIR=data_dir, read_json=read_json)
    real = gamedata.read_data_or_warn
    module.read_data_or_warn = types.FunctionType(real.__code__, module.__dict__, real.__name__, real.__defaults__)
    return module


# A stand-in connection that records what happens, in order, because the order of messages matters.
class RecordingPlayer:
    # `account` is the logged-in account; an empty one means nobody is logged in.
    def __init__(self, account="a"):
        self.account_id = account    # the logged-in account
        self.events = []             # what happened, as (kind, detail)

    # Records a log line.
    def log(self, text):
        self.events.append(("log", text))

    # Records a message sent to the game.
    def push(self, name, body):
        self.events.append((name, body))

    # Records an answer to a message.
    def reply(self, request, body):
        self.events.append(("reply", body))

    # The recorded kinds, without log lines.
    def sent(self):
        return [kind for kind, _detail in self.events if kind != "log"]

    # The first recorded detail of one kind.
    def first(self, kind):
        return next(detail for found, detail in self.events if found == kind)

    # The log lines.
    def lines(self):
        return [detail for kind, detail in self.events if kind == "log"]
