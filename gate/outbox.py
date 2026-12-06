# How a session sends: framed packets, server pushes and replies.

import net_recovery
from core.router import Request

# Every packet starts with two bytes saying how it is encoded. The numbers are the ones the game's own code uses.
# First byte, "not encrypted": 1 in the game. Used until login has agreed on a key.
CRYPTO_PLAIN = 1
# First byte, "RC4 encrypted": 2 in the game, whose cipher after login is RC4.
CRYPTO_RC4 = 2
# Second byte, "not compressed": 1 in the game. Its other value (2, LZ4) is one the game cannot receive.
COMPRESS_PLAIN = 1


# Sending, shared by game server and battle server connections so packets are built one way.
# The connection supplies `host` (the message encoder), `rc4_w` (the cipher, None before login) and the send lock.
class Outbox(net_recovery.Recoverable):
    # Sends the encoded message `packed_body`.
    # `plain` leaves it unencrypted, for login and reconnect answers, which the game reads before using its key.
    # One lock covers encrypting and sending, because a stream cipher needs packets to leave in the order they were encrypted.
    # `proto_id` is unused: it lets the (bytes, number) pair from gen_request be passed straight in.
    def send_packet(self, packed_body: bytes, proto_id: int, plain: bool = False) -> None:
        with self._send_lock:
            if plain or self.rc4_w is None:
                crypto, data = CRYPTO_PLAIN, packed_body
            else:
                crypto, data = CRYPTO_RC4, self.rc4_w.crypt(packed_body)
            self._send_frame(bytes([crypto, COMPRESS_PLAIN]) + data, counted=(crypto == CRYPTO_RC4))

    # Sends the message `name` with the fields `body` without being asked. One call, so features never build packets.
    def push(self, name: str, body: dict) -> None:
        self.send_packet(*self.host.gen_request(name, body))

    # Answers the request tagged `session_id` with `body`; `name` is the request's message, which defines the answer's fields.
    # Takes the parts one by one for code without a Request; `proto_id` is only passed on.
    def send_reply(self, name: str, session_id: int, body: dict, proto_id: int) -> None:
        self.send_packet(self.host.gen_response(name, session_id, body), proto_id)

    # Answers `request` with `body` if the game is waiting for an answer. The check is here so that no feature repeats it.
    def reply(self, request: Request, body: dict) -> None:
        if request.session_id is not None:
            self.send_reply(request.name, request.session_id, body, request.proto_id)
