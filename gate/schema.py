# Message definitions of the client protocol, built from the game data file.

import gamedata
import sproto as sprotolib

# The header in front of every message. The game's code looks it up by this name, so the server must use the same one.
HEADER_TYPE = "BasePackage"


# Loads every message the game and server exchange. Returns (the message list, the encoder for whole messages).
# A function, because the game server and the battle server each build their own at start.
def build_sproto() -> tuple:
    definitions = gamedata.table("protocol_messages")
    sp = sprotolib.Sproto()
    for name, fields in definitions["types"].items():
        sp.add_type(name, fields)
    for tag, name, request, response in definitions["protocols"]:
        sp.add_proto(tag, name, request, response)
    return sp, sprotolib.Host(sp, package=HEADER_TYPE)
