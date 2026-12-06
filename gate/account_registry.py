# Maps each account to its live gate and fight sessions so one can push through the other.

from typing import Optional
import threading


# Account -> the characters that the game reported creating in a fight and never removed.
# The gate forgets an account's entries at login, because they belong to the game's earlier run and its scene is gone.
LEAKED_NPCS: dict = {}


# The live sessions of one account.
class AccountState:
    # Starts without a session; `account_id` is the account they belong to.
    def __init__(self, account_id: str) -> None:
        self.account_id = account_id    # the account these sessions belong to
        self.lock = threading.Lock()    # keeps a register and an unregister of this account from overlapping
        self.gate_session = None    # the live gate session, or None
        self.fight_session = None    # the live fight session, or None


# All accounts that currently have a live session.
class AccountRegistry:
    # Starts empty.
    def __init__(self) -> None:
        self._lock = threading.Lock()    # guards the table of accounts
        self._accounts: dict = {}    # account name -> its state

    # The state of the account `account_id`, made when it has none.
    def _get_or_create(self, account_id: str) -> AccountState:
        with self._lock:
            state = self._accounts.get(account_id)
            if state is None:
                state = AccountState(account_id)
                self._accounts[account_id] = state
            return state

    # How many accounts have a live gate session. A session held for 120 s after its connection broke (the app was closed
    # or lost the network) has no player behind it, so it is not counted; it showed as a second player online.
    def count_gate_online(self) -> int:
        with self._lock:
            states = list(self._accounts.values())
        return sum(1 for st in states if st.gate_session is not None and not self._is_gone(st.gate_session))

    # Whether a session has lost its connection and only waits for a reconnect, or has ended.
    @staticmethod
    def _is_gone(session) -> bool:
        return bool(getattr(session, "_rec_detached", False) or getattr(session, "_rec_dead", False))

    # Records `session` as the gate session of the account.
    def register_gate(self, account_id: str, session) -> None:
        state = self._get_or_create(account_id)
        with state.lock:
            state.gate_session = session

    # Records `session` as the fight session of the account.
    def register_fight(self, account_id: str, session) -> None:
        state = self._get_or_create(account_id)
        with state.lock:
            state.fight_session = session

    # Forgets the gate session of the account, but only when it is still `session`, not a newer one.
    def unregister_gate(self, account_id: str, session) -> None:
        with self._lock:
            state = self._accounts.get(account_id)
        if state is None:
            return
        with state.lock:
            if state.gate_session is session:
                state.gate_session = None

    # Forgets the fight session of the account, but only when it is still `session`, not a newer one.
    def unregister_fight(self, account_id: str, session) -> None:
        with self._lock:
            state = self._accounts.get(account_id)
        if state is None:
            return
        with state.lock:
            if state.fight_session is session:
                state.fight_session = None

    # The state of the account `account_id`, or None when it has had no session.
    def get(self, account_id) -> Optional[AccountState]:
        with self._lock:
            return self._accounts.get(account_id)


# The one registry.
# The gate and the fight server import this same module, so a session that either registers is seen by the other.
REGISTRY = AccountRegistry()
