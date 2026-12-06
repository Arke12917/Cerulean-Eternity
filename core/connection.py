# What a feature may use of the connection it serves.

from typing import Optional, Protocol

from core.router import Request


# The few things every feature needs from a player's connection.
# Naming them keeps features out of the rest of the session, and lets tests use a stand-in.
class Connection(Protocol):
    account_id: str                  # the account's login name; the placeholder "guest" until login finishes
    client_channel: Optional[str]    # game version, found at login: "global", "cn", "ios" or "unknown"; None before
    uuid: Optional[int]              # the player's number as the game knows them, set at login; 0 before

    # Writes the line `text` to the server log.
    def log(self, text: str) -> None: ...

    # Sends the game the message `name` with the fields `body`, without being asked.
    def push(self, name: str, body: dict) -> None: ...

    # Answers the game's `request` with `body`, if the game is waiting for an answer.
    def reply(self, request: Request, body: dict) -> None: ...
