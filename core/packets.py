# Reading the packets the game sends, which the gate and the fight server receive in one format.

from typing import Optional, TYPE_CHECKING
import struct

import outbox
import sproto as sprotolib

if TYPE_CHECKING:
    from sproto import Host
    from sproto import Sproto


# The contents of a packet, decrypted when `crypto` says it came encrypted and `cipher` holds the key.
# `cipher` is None until the key is agreed, and until then the contents are read as they are.
def decrypt_inner(data: dict, crypto: int, cipher):
    if crypto == outbox.CRYPTO_RC4 and cipher is not None:
        return cipher.crypt(data)
    return data


# Decodes a decrypted packet into (proto id, proto name, session id, body).
# It returns None when the packet is too short or its header does not decode, and logs why.
# `sp` holds the definitions of the messages and `host` reads their header.
# `data` is the packet after decryption: 8 bytes for the player, 8 for the message, then the packed message.
# `log` writes a line and `tag` begins it, so the gate and the fight server keep their own prefixes.
def decode_request(sp: "Sproto", host: "Host", data: dict, log, tag: str) -> Optional[tuple]:
    if len(data) < 16:
        log(f"{tag} short packet ({len(data)}B)")
        return None
    proto_id = struct.unpack(">Q", data[8:16])[0]
    packed = data[16:]
    try:
        bin_ = sprotolib.unpack(packed)
        header, hlen = host._decode_header(bin_)
        content = bin_[hlen:]
        session_id = header.get("session")
        typ = header.get("type")
    except Exception as e:
        log(f"{tag} decode error: {e}")
        return None

    proto = sp.protos.get(proto_id) or (sp.protos.get(typ) if typ else None)
    proto_name = proto[0] if proto else None
    req_type = proto[1] if proto else None
    body = None
    if req_type and content:
        try:
            body = sp.decode(req_type, content)
        except Exception as e:
            log(f"{tag} body decode error for {proto_name}: {e}")
    return proto_id, proto_name, session_id, body
