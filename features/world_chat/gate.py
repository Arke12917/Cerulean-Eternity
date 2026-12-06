# World chat on the game server: answers the chat messages and delivers each message to its channel.

from typing import Callable

import clock
import state_store
from core import directory
from core.connection import Connection
from core.router import Request, Router
from features.world_chat import rules


# One player's side of World chat.
class WorldChat:
    # `player` is the connection; `online_count` gives how many players are connected, which only the server knows.
    def __init__(self, player: Connection, online_count: Callable[[], int]) -> None:
        self._player = player                # the connection this chat belongs to
        self._online_count = online_count    # asked for the "online" number in the chat window

    # Tells `router` which messages are World chat's, so that this list lives with the feature.
    def register(self, router: Router) -> None:
        router.add("c2gs_join_word_channel", self._on_join)
        router.add("c2gs_word_chat_msg", self._on_message)
        router.add("c2gs_chat_online_num", self._on_online_count)

    # Takes the player out of the channel when the connection closes, so messages stop being sent to it.
    def leave(self) -> None:
        rules.CHANNELS.leave(self._player.account_id, self._player)

    # Joins a channel (`request` names one, or none for any) and answers with the channel and its size.
    def _on_join(self, request: Request) -> None:
        wanted = int(request.body.get("channel_id") or rules.NO_CHANNEL)
        error, channel, size = rules.CHANNELS.join(self._player.account_id, self._player, wanted)
        self._player.reply(request, {"errcode": error, "channel_id": channel, "role_num": size})
        self._player.log(f"[gate] {request.name} wanted={wanted} -> err={error} channel={channel} members={size}")

    # Sends one chat message: answers whether it was accepted, then delivers it to the whole channel.
    def _on_message(self, request: Request) -> None:
        message = request.body.get("chat_msg") or {}
        error, text = rules.CHANNELS.accept_message(self._player.account_id, message.get("msg"))
        self._player.reply(request, {"errcode": error})
        if error != rules.OK:
            self._player.log(f"[gate] world chat from {self._player.account_id} refused (no channel, empty, too long or too soon)")
            return
        profile = state_store.load_profile(self._player.account_id)
        chat_info = {
            "speaker": rules.speaker_info(self._player.account_id, profile),
            "msg": {"type": int(message.get("type") or 0), "msg": text, "role_uuid": directory.uuid_of(self._player.account_id)},
            "send_time": int(clock.time()),
        }
        self._deliver(chat_info, text)

    # Pushes `chat_info` to every member of the channel; `text` is only for the log.
    # A failure for one member is logged and the others still get the message.
    def _deliver(self, chat_info: dict, text: str) -> None:
        members = rules.CHANNELS.recipients(self._player.account_id)
        for member in members:
            try:
                member.push("gs2c_word_chat_info", {"chat_info": chat_info})
            except Exception as error:
                self._player.log(f"[gate] world chat delivery failed: {error}")
        channel = rules.CHANNELS.channel_of(self._player.account_id)
        self._player.log(f"[gate] world chat {self._player.account_id} ch={channel} -> {len(members)} recipient(s): {text[:60]!r}")

    # Answers with the number of players online, shown in the chat window.
    def _on_online_count(self, request: Request) -> None:
        self._player.reply(request, {"errcode": rules.OK, "online_num": self._online_count()})

    # At login, tells the game chat is open (status 1). An error is only logged.
    def push_status(self) -> None:
        try:
            self._player.push("gs2c_chat_data", {"chat_status": 1})
        except Exception as error:
            self._player.log(f"[gate] push chat status failed: {error}")
