# Encoder and decoder for the client's sproto message format.

from typing import Optional
import struct
import clock as time

# The field type code of an integer.
SPROTO_TINTEGER = 0
# The field type code of a boolean.
SPROTO_TBOOLEAN = 1
# The field type code of a string or of bytes.
SPROTO_TSTRING = 2
# The field type code of a double.
SPROTO_TDOUBLE = 3
# The field type code of a nested message.
SPROTO_TSTRUCT = 4
# The flag that is added to a field type code when the field is a list.
SPROTO_TARRAY = 0x80


# The 16 bit number at offset `o` of `b`, low byte first.
def _u16(b: bytes, o: int) -> int:
    return b[o] | (b[o + 1] << 8)


# The 32 bit number at offset `o` of `b`, low byte first.
def _u32(b: bytes, o: int) -> int:
    return b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)


# One field of a message type.
class Field:
    __slots__ = ("name", "tag", "type", "st", "key", "extra", "map")    # no per-object dict: the schema has many fields

    # Starts a field with no name, no tag and no type.
    def __init__(self) -> None:
        self.name = None    # the name of the field
        self.tag = -1    # the number that identifies the field in the message, -1 until set
        self.type = -1    # the type code, with the list flag added for a list
        self.st = None    # the name of the nested type, for a field that is a message
        self.key = -1    # the tag of the key field, for a field that is a map
        self.extra = 0    # not used by this server
        self.map = 0    # 1 when the field is a map


# A message type: its fields by tag and name.
class SprotoType:
    __slots__ = ("name", "fields", "maxn", "base", "n", "by_tag", "by_name")    # no per-object dict: the schema has many types

    # Starts a message type with no fields.
    def __init__(self) -> None:
        self.name = None    # the name of the type
        self.fields: list = []    # the fields, in the order of their tags
        self.maxn = 0    # the number of fields
        self.base = -1    # not used by this server
        self.n = 0    # the number of fields
        self.by_tag: dict = {}    # tag -> field
        self.by_name: dict = {}    # name -> field


# Splits a message `chunk` into its field count, the header words of its fields and the data after them.
def _decode_struct_fields(chunk: bytes) -> tuple:
    if len(chunk) < 2:
        raise ValueError("chunk too small")
    fn = _u16(chunk, 0)
    header_vals = [_u16(chunk, 2 + i * 2) for i in range(fn)]
    data = chunk[2 + fn * 2:]
    return fn, header_vals, data


# The zero-packed form of `src`, as the protocol sends it.
# Every 8 bytes become a mask byte and the bytes that are not zero, and runs of full groups share one header.
def pack(src: bytes) -> bytes:
    out = bytearray()
    ff_desstart = None
    ff_n = 0
    srcsz = len(src)
    i = 0
    while i < srcsz:
        seg = src[i:i + 8]
        if len(seg) < 8:
            seg = seg + b"\x00" * (8 - len(seg))
        header = 0
        body = bytearray()
        notzero = 0
        for bit in range(8):
            if seg[bit] != 0:
                notzero += 1
                header |= (1 << bit)
                body.append(seg[bit])
        if (notzero == 7 or notzero == 6) and ff_n > 0:
            notzero = 8
        if notzero == 8:
            if ff_n > 0:
                ff_n += 1
                out += seg
                if ff_n == 256:
                    out[ff_desstart + 1] = 255
                    ff_n = 0
                    ff_desstart = None
            else:
                ff_desstart = len(out)
                out.append(0xff)
                out.append(0)
                out += seg
                ff_n = 1
        else:
            if ff_n > 0:
                out[ff_desstart + 1] = ff_n - 1
                ff_n = 0
                ff_desstart = None
            out.append(header)
            out += body
        i += 8
    if ff_n > 0:
        out[ff_desstart + 1] = ff_n - 1
    return bytes(out)


# The bytes that `pack` made `src` from.
def unpack(src: bytes) -> bytes:
    out = bytearray()
    i = 0
    n = len(src)
    while i < n:
        header = src[i]
        i += 1
        if header == 0xff:
            count = (src[i] + 1) * 8
            i += 1
            out += src[i:i + count]
            i += count
        else:
            for bit in range(8):
                if header & (1 << bit):
                    out.append(src[i])
                    i += 1
                else:
                    out.append(0)
    return bytes(out)


# The registry of message types and protocols.
class Sproto:
    # Starts without types or protocols.
    def __init__(self) -> None:
        self.types: dict = {}    # type name -> message type
        self.protos: dict = {}    # protocol number -> (name, request type, response type)
        self.proto_by_name: dict = {}    # protocol name -> (number, request type, response type)

    # Adds the message type `name` from its `fields`, each given as (name, tag, type text), and gives it.
    # A type text starting with "*" is a list, and a name in brackets after the type is the key of a map.
    def add_type(self, name, fields):
        st = SprotoType()
        st.name = name
        for (fname, tag, typestr) in fields:
            f = Field()
            f.name = fname
            f.tag = tag
            is_array = typestr.startswith("*")
            core = typestr[1:] if is_array else typestr
            mapkey = None
            if "(" in core and core.endswith(")"):
                base, k = core[:-1].split("(", 1)
                core = base
                try:
                    mapkey = int(k)
                except ValueError:
                    mapkey = None
            base_type = {
                "integer": SPROTO_TINTEGER,
                "boolean": SPROTO_TBOOLEAN,
                "string": SPROTO_TSTRING,
                "binary": SPROTO_TSTRING,
                "double": SPROTO_TDOUBLE,
            }.get(core, SPROTO_TSTRUCT)
            f.type = base_type | (SPROTO_TARRAY if is_array else 0)
            if base_type == SPROTO_TSTRUCT:
                f.st = core
            if mapkey is not None:
                f.key = mapkey
                f.map = 1
            st.fields.append(f)
            st.by_tag[tag] = f
            st.by_name[fname] = f
        st.fields.sort(key=lambda x: x.tag)
        st.n = len(st.fields)
        st.maxn = st.n
        self.types[name] = st
        return st

    # Adds the protocol `name` with the number `tag`, its request type `req` and its response type `resp`.
    def add_proto(self, tag: int, name: str, req: Optional[str], resp: Optional[str]) -> None:
        self.protos[tag] = (name, req, resp)
        self.proto_by_name[name] = (tag, req, resp)

    # The bytes of the message `obj` as the type `typename`; fields that are missing or None are left out.
    # Small integers sit in the header word and everything else follows as a length and its data.
    def encode(self, typename, obj) -> bytes:
        st = self.types[typename]
        header = []
        data = bytearray()
        lasttag = -1
        for f in st.fields:
            if obj is None or f.name not in obj or obj[f.name] is None:
                continue
            val = obj[f.name]
            tag = f.tag
            gap = tag - lasttag - 1
            if gap > 0:
                header.append((gap - 1) * 2 + 1)
            lasttag = tag
            ftype = f.type
            if ftype & SPROTO_TARRAY:
                blob = self._encode_array(f, val)
                header.append(0)
                data += struct.pack("<I", len(blob)) + blob
            else:
                t = ftype
                if t in (SPROTO_TINTEGER, SPROTO_TBOOLEAN):
                    u = (1 if val else 0) if t == SPROTO_TBOOLEAN else int(val)
                    if 0 <= u < 0x7fff:
                        header.append((u + 1) * 2)
                    elif -0x80000000 <= u <= 0x7fffffff:
                        header.append(0)
                        data += struct.pack("<I", 4) + struct.pack("<i", u)
                    else:
                        header.append(0)
                        data += struct.pack("<I", 8) + struct.pack("<q", u)
                elif t == SPROTO_TDOUBLE:
                    header.append(0)
                    data += struct.pack("<I", 8) + struct.pack("<d", float(val))
                elif t == SPROTO_TSTRING:
                    raw = val.encode("utf-8") if isinstance(val, str) else bytes(val)
                    header.append(0)
                    data += struct.pack("<I", len(raw)) + raw
                elif t == SPROTO_TSTRUCT:
                    blob = self.encode(f.st, val)
                    header.append(0)
                    data += struct.pack("<I", len(blob)) + blob
                else:
                    raise ValueError("unknown field type %d" % t)
        out = struct.pack("<H", len(header))
        for h in header:
            out += struct.pack("<H", h)
        return out + bytes(data)

    # The bytes of the list `arr` for the field `f`; integers use 4 bytes each, or 8 when one does not fit.
    def _encode_array(self, f, arr):
        t = f.type & (~SPROTO_TARRAY)
        out = bytearray()
        if t == SPROTO_TINTEGER:
            if arr:
                need8 = any(not (-0x80000000 <= v <= 0x7fffffff) for v in arr)
                esz = 8 if need8 else 4
                out.append(esz)
                for v in arr:
                    out += struct.pack("<q" if esz == 8 else "<i", v)
        elif t == SPROTO_TBOOLEAN:
            for v in arr:
                out.append(1 if v else 0)
        elif t == SPROTO_TDOUBLE:
            if arr:
                out.append(8)
                for v in arr:
                    out += struct.pack("<d", float(v))
        elif t == SPROTO_TSTRING:
            for v in arr:
                raw = v.encode("utf-8") if isinstance(v, str) else bytes(v)
                out += struct.pack("<I", len(raw)) + raw
        else:
            for v in arr:
                blob = self.encode(f.st, v)
                out += struct.pack("<I", len(blob)) + blob
        return bytes(out)

    # The message of the type `typename` that `chunk` holds, as a dict; fields the type does not know are skipped.
    def decode(self, typename, chunk) -> dict:
        st = self.types[typename]
        fn, header_vals, data = _decode_struct_fields(chunk)
        result = {}
        tag = -1
        data_off = 0
        for v in header_vals:
            if v & 1:
                tag += (v + 1) // 2
                continue
            tag += 1
            f = st.by_tag.get(tag)
            if v == 0:
                if data_off + 4 > len(data):
                    break
                sz = _u32(data, data_off)
                data_off += 4
                blob = data[data_off:data_off + sz]
                data_off += sz
                if f is not None:
                    result[f.name] = self._decode_data_field(f, blob)
            else:
                if f is not None:
                    result[f.name] = ((v // 2) - 1) if f.type != SPROTO_TBOOLEAN else (((v // 2) - 1) != 0)
        return result

    # The value of the field `f` from its data `blob`; a string that is not UTF-8 stays as bytes.
    def _decode_data_field(self, f, blob):
        t = f.type & (~SPROTO_TARRAY)
        if f.type & SPROTO_TARRAY:
            return self._decode_array(f, blob)
        if t == SPROTO_TINTEGER:
            if len(blob) == 4:
                return struct.unpack("<i", blob)[0]
            elif len(blob) == 8:
                return struct.unpack("<q", blob)[0]
            return int.from_bytes(blob, "little", signed=True)
        elif t == SPROTO_TDOUBLE:
            return struct.unpack("<d", blob)[0]
        elif t == SPROTO_TBOOLEAN:
            return blob[0] != 0 if blob else False
        elif t == SPROTO_TSTRING:
            try:
                return blob.decode("utf-8")
            except UnicodeDecodeError:
                return blob
        elif t == SPROTO_TSTRUCT:
            return self.decode(f.st, blob)
        return blob

    # The list of the field `f` from its data `blob`.
    def _decode_array(self, f, blob):
        t = f.type & (~SPROTO_TARRAY)
        out: list = []
        o = 0
        if t == SPROTO_TINTEGER:
            if not blob:
                return out
            esz = blob[0]
            o = 1
            while o + esz <= len(blob):
                out.append(struct.unpack("<q" if esz == 8 else "<i", blob[o:o + esz])[0])
                o += esz
        elif t == SPROTO_TBOOLEAN:
            for c in blob:
                out.append(c != 0)
        elif t == SPROTO_TDOUBLE:
            o = 1 if blob else 0
            while o + 8 <= len(blob):
                out.append(struct.unpack("<d", blob[o:o + 8])[0])
                o += 8
        elif t == SPROTO_TSTRING:
            while o + 4 <= len(blob):
                sz = _u32(blob, o)
                o += 4
                out.append(blob[o:o + sz].decode("utf-8", "replace"))
                o += sz
        else:
            while o + 4 <= len(blob):
                sz = _u32(blob, o)
                o += 4
                out.append(self.decode(f.st, blob[o:o + sz]))
                o += sz
        return out


# Packs and unpacks whole messages for one connection.
class Host:
    # Keeps the protocol registry `sp` and the name of the type of the message header, `package`.
    def __init__(self, sp: Sproto, package: str = "BasePackage") -> None:
        self.sp = sp    # the registry of types and protocols
        self.package = package    # the type of the header that every message starts with

    # Reads one `packed` message.
    # A request gives ("REQUEST", name, tag, session, body, ud).
    # A response gives ("RESPONSE", session, ud, content), and its content is left to the caller.
    def dispatch(self, packed) -> tuple:
        bin_ = unpack(packed)
        header, hlen = self._decode_header(bin_)
        content = bin_[hlen:]
        if header.get("type"):
            tag = header["type"]
            proto = self.sp.protos.get(tag)
            name = proto[0] if proto else None
            req_type = proto[1] if proto else None
            body = self.sp.decode(req_type, content) if (req_type and content) else None
            return ("REQUEST", name, tag, header.get("session"), body, header.get("ud"))
        else:
            return ("RESPONSE", header.get("session"), header.get("ud"), content)

    # The header of the unpacked message `bin_` as a dict, and how many bytes it takes.
    def _decode_header(self, bin_: bytes) -> tuple:
        fn, header_vals, data = _decode_struct_fields(bin_)
        st = self.sp.types[self.package]
        result = {}
        tag = -1
        data_off = 0
        for v in header_vals:
            if v & 1:
                tag += (v + 1) // 2
                continue
            tag += 1
            f = st.by_tag.get(tag)
            if v == 0:
                sz = _u32(data, data_off)
                data_off += 4
                blob = data[data_off:data_off + sz]
                data_off += sz
                if f is not None:
                    result[f.name] = self._decode_data_field_hdr(f, blob)
            else:
                if f is not None:
                    result[f.name] = ((v // 2) - 1)
        consumed = 2 + fn * 2 + data_off
        return result, consumed

    # The value of the header field `f` from its data `blob`.
    def _decode_data_field_hdr(self, f, blob):
        if f.type == SPROTO_TINTEGER:
            if len(blob) == 4:
                return struct.unpack("<i", blob)[0]
            if len(blob) == 8:
                return struct.unpack("<q", blob)[0]
            return int.from_bytes(blob, "little", signed=True)
        if f.type == SPROTO_TSTRUCT:
            return self.sp.decode(f.st, blob)
        if f.type == SPROTO_TSTRING:
            return blob.decode("utf-8", "replace")
        return blob

    # The packed response to the request `session` for the protocol `proto_name`; `ud` defaults to the time.
    def gen_response(self, proto_name, session, body: dict, ud=None):
        tag, req, resp = self.sp.proto_by_name[proto_name]
        header = {"session": session}
        header["ud"] = ud if ud is not None else {"timestamp": int(time.time())}
        hblob = self.sp.encode(self.package, header)
        if resp and body is not None:
            cblob = self.sp.encode(resp, body)
            return pack(hblob + cblob)
        return pack(hblob)

    # The packed request for `proto_name` and its tag; the session is only set when given, and `ud` defaults to the time.
    def gen_request(self, proto_name: str, body: dict, session=None, ud=None) -> tuple:
        tag, req, resp = self.sp.proto_by_name[proto_name]
        header = {"type": tag}
        if session is not None:
            header["session"] = session
        header["ud"] = ud if ud is not None else {"timestamp": int(time.time())}
        hblob = self.sp.encode(self.package, header)
        if req and body is not None:
            cblob = self.sp.encode(req, body)
            return pack(hblob + cblob), tag
        return pack(hblob), tag
