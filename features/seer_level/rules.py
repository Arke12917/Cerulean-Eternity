# The role info the game shows for the player.

# The name shown before anyone is logged in, the game's own default for the player.
UNNAMED = "Wanderer"
# The column of the game's time table the game reads event times from; "Abroad" is its overseas one.
TIME_SCHEME = "Abroad"


# The player's role info with their name, Seer level and experience. `now` is sent as both the login and creation time.
def role_info(name: str, level: int, experience: int, now: int) -> dict:
    return {"name": name, "lv": level, "last_login_time": now, "coin": 0, "diamond": 0, "exp": experience,
            "reg_day": 0, "create_time": now, "museum_coin": 0, "initial_number": 0, "time_zone": 0,
            "time_scheme": TIME_SCHEME}


SYSTEM_COUNT = 80    # the game's systems (its screens and modes) are numbered 1 to 80


# The open systems: every numbered one not still locked by level or waiting for a story node, plus the unnumbered ones
# (above SYSTEM_COUNT) whose node is finished. `by_node` is system -> the node that opens it, `finished` the finished nodes.
# Before, only two systems waited for a node; the Babel Tower (59, opened by node 300020) was open from the start.
def open_systems(locked: set, finished: list, by_node: dict) -> list:
    waiting = {system for system, node in by_node.items() if node not in finished}
    opened = [system for system in range(1, SYSTEM_COUNT + 1) if system not in locked and system not in waiting]
    opened.extend(system for system in sorted(by_node) if system > SYSTEM_COUNT and system not in waiting)
    return opened
