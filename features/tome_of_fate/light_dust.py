# The Light Dust of the Tome of Fate run being played, which the fight server earns and spends.

from core.connection import Connection
from features.tome_of_fate import data


# One player's run Light Dust.
class RunLightDust:
    # `player` is the connection. `amount` does not exist until the fight server first sets it.
    # The fight server relies on that: one reader assumes 0, and another gives up with an error.
    def __init__(self, player: Connection) -> None:
        self._player = player    # the connection this belongs to

    # Sets the amount and, with `notify`, tells the game. Without an account nothing is sent.
    def set(self, value: int, notify: bool = True) -> None:
        self.amount = int(value)    # the run's Light Dust
        if not self._player.account_id or not notify:
            return
        self._player.push("gs2c_virtual_res_update", {"id": data.LIGHT_DUST_ITEM, "count": self.amount, "source": 0})
        self._player.log(f"[gate] run Light Dust = {self.amount}")
