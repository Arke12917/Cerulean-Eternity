# The numbers and lists the fight server connection uses.

import gamedata

FAST_LOGIN_PROTO_ID = 649    # the id of the fast login message, which is answered in plain before the key exists
RC4_COUNTER_START = 4        # the counter the connection's key starts at, which the game's client expects

# Magic ids a report may hold without being logged: a report made only of them is left out of the log, and its handler ends there.
DODGE_NOISE_MAGICS = {102031, 102032, 1999256, 1999334, 1999185, 1999257}
# Messages the game sends all the time, which are never logged (from the data file).
NOISE_PROTOS = gamedata.table("always_noise_recv_proto_names")
