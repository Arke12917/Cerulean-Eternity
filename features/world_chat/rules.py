# World chat: which player is in which channel, and which messages may be sent.

from typing import Optional
import threading
import time

from features.seer_level import seer
from core import directory

# The four limits are the game's own settings, from its system_commcfg table.
# Channels are numbered from 1 to this (WorldChannelNumLimit).
MAX_CHANNELS = 999
# How many players one channel holds (PerWorldChannelRoleNumLimit).
CHANNEL_CAPACITY = 600
# Seconds a player must wait between two messages (WorldChatCDTTL).
SEND_COOLDOWN = 5.0
# The longest message, in characters (ChatMsgLenLimit).
MAX_MESSAGE_LENGTH = 600

# "No channel": channels are numbered from 1. In a join request it means "any channel".
NO_CHANNEL = 0
# The error number for success, from the game's error table.
OK = 0
# "Join or message refused". Not in the game's error table: the game only sees a failure and shows no message.
REFUSED = 1
# Control characters that may stay in a message: line breaks and tabs shape text; the others are removed.
KEPT_CONTROL_CHARACTERS = "\n\t"
# Stands for "this player has never sent a message": far enough in the past that the delay is over.
NEVER_SENT = -1e9


# The message text without control characters and without surrounding blank space.
def clean_text(text: Optional[str]) -> str:
    return "".join(c for c in str(text or "") if c >= " " or c in KEPT_CONTROL_CHARACTERS).strip()


# Who is in which channel. There is one shared instance, because all connections chat with each other.
# A member is whatever object the caller delivers messages to; it is only stored and compared.
class Channels:
    # Starts empty: channels exist only while players are in them, and nothing is saved.
    def __init__(self) -> None:
        self._lock = threading.Lock()                          # connections run on separate threads
        self._members: dict[int, dict[str, object]] = {}       # channel -> account -> member, to deliver to a channel
        self._channel_of: dict[str, int] = {}                  # account -> its channel, so a player is in only one
        self._last_send: dict[str, float] = {}                 # account -> when it last sent, to enforce the delay

    # Puts the account in channel `requested`, or in its current or the first free one for NO_CHANNEL.
    # Returns (error number, channel, players in it), the three things the game shows.
    def join(self, account_id: str, member: object, requested: int = NO_CHANNEL) -> tuple[int, int, int]:
        with self._lock:
            current = self._channel_of.get(account_id)
            if requested:
                if not 1 <= int(requested) <= MAX_CHANNELS:
                    return REFUSED, NO_CHANNEL, 0
                if int(requested) != current and self._is_full(int(requested)):
                    return REFUSED, NO_CHANNEL, 0
                target = int(requested)
            else:
                target = current or self._first_free_channel()
                if not target:
                    return REFUSED, NO_CHANNEL, 0
            if current and current != target:
                self._members.get(current, {}).pop(account_id, None)
            self._members.setdefault(target, {})[account_id] = member
            self._channel_of[account_id] = target
            return OK, target, len(self._members[target])

    # Whether `channel` has no room left. The caller holds the lock.
    def _is_full(self, channel: int) -> bool:
        return len(self._members.get(channel, {})) >= CHANNEL_CAPACITY

    # The lowest numbered channel with room, or NO_CHANNEL; lowest first so that players meet each other.
    # The caller holds the lock.
    def _first_free_channel(self) -> int:
        return next((channel for channel in range(1, MAX_CHANNELS + 1) if not self._is_full(channel)), NO_CHANNEL)

    # Takes the account out of its channel when `member`'s connection closes.
    # `member` is compared so that an old connection closing late cannot remove the same player's newer one.
    def leave(self, account_id: str, member: object) -> None:
        with self._lock:
            channel = self._channel_of.get(account_id)
            if channel and self._members.get(channel, {}).get(account_id) is member:
                self._members[channel].pop(account_id, None)
                self._channel_of.pop(account_id, None)

    # The account's channel, or NO_CHANNEL.
    def channel_of(self, account_id: str) -> int:
        with self._lock:
            return self._channel_of.get(account_id, NO_CHANNEL)

    # Checks a message and, if it may be sent, starts the delay. Returns (error number, cleaned text).
    # One step under one lock, so two messages sent together cannot both pass the delay.
    def accept_message(self, account_id: str, text: Optional[str]) -> tuple[int, str]:
        text = clean_text(text)
        if not text or len(text) > MAX_MESSAGE_LENGTH:
            return REFUSED, ""
        now = time.monotonic()
        with self._lock:
            if not self._channel_of.get(account_id):
                return REFUSED, ""
            if now - self._last_send.get(account_id, NEVER_SENT) < SEND_COOLDOWN:
                return REFUSED, ""
            self._last_send[account_id] = now
        return OK, text

    # Every member of the account's channel, itself included: the game shows a player's own message only when it comes back.
    def recipients(self, account_id: str) -> list:
        with self._lock:
            channel = self._channel_of.get(account_id)
            return list(self._members.get(channel, {}).values()) if channel else []


# The channels shared by every connection of this server.
CHANNELS = Channels()


# Returns `sessions_online` as a number. Nothing calls it: it is on the list of things to remove.
def online_count(sessions_online) -> int:
    return int(sessions_online)


# The sender as the game shows them beside a message, built from the account's `profile`.
def speaker_info(account_id: str, profile: dict) -> dict:
    return {
        "uuid": directory.uuid_of(account_id),
        "icon": int(profile.get("face_id") or directory.DEFAULT_AVATAR),
        "lv": seer.level_in_profile(profile),
        "name": directory.display_name(account_id, profile),
        "title": int(profile.get("worn_title") or 0),
        "position": 0,       # rank in a guild: 0, as this server has no guilds
        "guild_name": "",    # empty for the same reason
    }
