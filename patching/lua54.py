# Reads and writes the bytecode of one Lua 5.4 chunk, so a patch can swap single functions of it.
# A chunk is a header followed by one main function, and a function holds its own code, its constants, its upvalues, the functions nested in it and its debug information.
# Everything is read into plain fields and written back in the same order, so a chunk that is read and written again is byte for byte the same.
# The layout is the one `ldump.c` writes and `lundump.c` reads in Lua 5.4: sizes are written as groups of 7 bits, most significant first, with the last byte marked by 0x80.
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
import struct

# The header every Lua 5.4 chunk starts with: the signature, the version and format, the check data, the sizes of an instruction, an integer and a float, and one integer and one float to check them by.
HEADER = b"\x1bLua\x54\x00\x19\x93\r\n\x1a\n\x04\x08\x08" + struct.pack("<q", 0x5678) + struct.pack("<d", 370.5)
# The kinds of constant (the tag byte that comes before each one) that carry no value, a float or integer, or a string.
TAG_NIL, TAG_FALSE, TAG_TRUE, TAG_INT, TAG_FLOAT, TAG_SHORT_STRING, TAG_LONG_STRING = 0, 1, 17, 3, 19, 4, 20


# Raised when bytes are not a chunk this module can read.
class BytecodeError(ValueError):
    pass


# One constant of a function: its tag byte and the bytes that follow it (a number, a string, or nothing).
@dataclass
class Constant:
    tag: int
    payload: bytes


# One upvalue of a function: whether it is a local of the enclosing function, its index, and its kind.
@dataclass
class Upvalue:
    in_stack: int
    index: int
    kind: int


# One function with everything nested in it.
@dataclass
class Proto:
    # The name of the source file, or None when the function takes its enclosing function's.
    source: Optional[bytes] = None
    line_defined: int = 0
    last_line_defined: int = 0
    num_params: int = 0
    is_vararg: int = 0
    max_stack: int = 0
    # The instructions, as the raw 4-byte words.
    code: List[bytes] = field(default_factory=list)
    constants: List[Constant] = field(default_factory=list)
    upvalues: List[Upvalue] = field(default_factory=list)
    protos: List["Proto"] = field(default_factory=list)
    # The debug information: a line delta for each instruction, the absolute lines, the local variables as (name, first pc, last pc), and the names of the upvalues.
    line_info: bytes = b""
    abs_line_info: List[Tuple[int, int]] = field(default_factory=list)
    local_vars: List[Tuple[Optional[bytes], int, int]] = field(default_factory=list)
    upvalue_names: List[Optional[bytes]] = field(default_factory=list)


# A chunk: how many upvalues its main function has, and the main function.
@dataclass
class Chunk:
    num_upvalues: int
    main: Proto


# A cursor over the bytes of a chunk.
class _Reader:
    # Starts at the beginning of `data`.
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    # The next `count` bytes.
    def take(self, count: int) -> bytes:
        if self.pos + count > len(self.data):
            raise BytecodeError("the chunk ends in the middle of a value")
        out = self.data[self.pos:self.pos + count]
        self.pos += count
        return out

    # The next size: groups of 7 bits, the last group marked with 0x80.
    def size(self) -> int:
        value = 0
        while True:
            byte = self.take(1)[0]
            value = (value << 7) | (byte & 0x7F)
            if byte & 0x80:
                return value

    # The next string, or None for the null string (size 0).
    def string(self) -> Optional[bytes]:
        size = self.size()
        return None if size == 0 else self.take(size - 1)


# The bytes of `value` as a size: groups of 7 bits, most significant first, the last byte marked with 0x80.
def _size_bytes(value: int) -> bytes:
    groups = [value & 0x7F]
    value >>= 7
    while value:
        groups.append(value & 0x7F)
        value >>= 7
    groups[0] |= 0x80
    return bytes(reversed(groups))


# The bytes of the string `value`: its size plus one, then its bytes; the null string is size 0.
def _string_bytes(value: Optional[bytes]) -> bytes:
    return _size_bytes(0) if value is None else _size_bytes(len(value) + 1) + value


# One constant read from `reader`.
def _read_constant(reader: _Reader) -> Constant:
    tag = reader.take(1)[0]
    if tag in (TAG_NIL, TAG_FALSE, TAG_TRUE):
        return Constant(tag, b"")
    if tag in (TAG_INT, TAG_FLOAT):
        return Constant(tag, reader.take(8))
    if tag in (TAG_SHORT_STRING, TAG_LONG_STRING):
        return Constant(tag, _string_bytes(reader.string()))
    raise BytecodeError(f"unknown constant tag {tag}")


# One function read from `reader`.
def _read_proto(reader: _Reader) -> Proto:
    proto = Proto(source=reader.string(), line_defined=reader.size(), last_line_defined=reader.size())
    proto.num_params, proto.is_vararg, proto.max_stack = reader.take(1)[0], reader.take(1)[0], reader.take(1)[0]
    proto.code = [reader.take(4) for _ in range(reader.size())]
    proto.constants = [_read_constant(reader) for _ in range(reader.size())]
    proto.upvalues = [Upvalue(*reader.take(3)) for _ in range(reader.size())]
    proto.protos = [_read_proto(reader) for _ in range(reader.size())]
    proto.line_info = reader.take(reader.size())
    proto.abs_line_info = [(reader.size(), reader.size()) for _ in range(reader.size())]
    proto.local_vars = [(reader.string(), reader.size(), reader.size()) for _ in range(reader.size())]
    proto.upvalue_names = [reader.string() for _ in range(reader.size())]
    return proto


# The chunk in `data`.
def parse(data: bytes) -> Chunk:
    if data[:len(HEADER)] != HEADER:
        raise BytecodeError("not a Lua 5.4 chunk with the sizes the game uses")
    reader = _Reader(data)
    reader.pos = len(HEADER)
    num_upvalues = reader.take(1)[0]
    chunk = Chunk(num_upvalues, _read_proto(reader))
    if reader.pos != len(data):
        raise BytecodeError("there are bytes after the chunk")
    return chunk


# The bytes of the function `proto` and everything nested in it.
def _proto_bytes(proto: Proto) -> bytes:
    out = [_string_bytes(proto.source), _size_bytes(proto.line_defined), _size_bytes(proto.last_line_defined),
           bytes([proto.num_params, proto.is_vararg, proto.max_stack]), _size_bytes(len(proto.code)), b"".join(proto.code),
           _size_bytes(len(proto.constants))]
    out += [bytes([constant.tag]) + constant.payload for constant in proto.constants]
    out += [_size_bytes(len(proto.upvalues))] + [bytes([up.in_stack, up.index, up.kind]) for up in proto.upvalues]
    out += [_size_bytes(len(proto.protos))] + [_proto_bytes(child) for child in proto.protos]
    out += [_size_bytes(len(proto.line_info)), proto.line_info, _size_bytes(len(proto.abs_line_info))]
    out += [_size_bytes(pc) + _size_bytes(line) for pc, line in proto.abs_line_info]
    out += [_size_bytes(len(proto.local_vars))]
    out += [_string_bytes(name) + _size_bytes(start) + _size_bytes(end) for name, start, end in proto.local_vars]
    out += [_size_bytes(len(proto.upvalue_names))] + [_string_bytes(name) for name in proto.upvalue_names]
    return b"".join(out)


# The bytes of `chunk`.
def dump(chunk: Chunk) -> bytes:
    return HEADER + bytes([chunk.num_upvalues]) + _proto_bytes(chunk.main)


# Every function of the chunk, the main function first and each function followed by those nested in it: the order `luac -l` lists them in.
def functions(chunk: Chunk) -> List[Proto]:
    out: List[Proto] = []

    def visit(proto: Proto) -> None:
        out.append(proto)
        for child in proto.protos:
            visit(child)

    visit(chunk.main)
    return out


# True when the chunk in `data` has no debug information: no line numbers and no local names in its main function.
def is_stripped(data: bytes) -> bool:
    main = parse(data).main
    return not main.line_info and not main.local_vars


# Gives a name to every upvalue of the chunk that has none, and returns True when it named any.
# A chunk made with `luac -s` has no upvalue names, and unluac stops on it when it prints an assignment to one.
# The main function's upvalue is the global table, `_ENV`; a nested function's upvalue takes its parent's name when it is the parent's own upvalue.
# Any other upvalue (a local of the parent) gets a made-up name from its depth and place, the same one every time.
def name_upvalues(chunk: Chunk) -> bool:
    named = False

    def visit(proto: Proto, parent: Optional[Proto], depth: int) -> None:
        nonlocal named
        if len(proto.upvalue_names) < len(proto.upvalues):
            names: List[Optional[bytes]] = list(proto.upvalue_names)
            for place, upvalue in enumerate(proto.upvalues):
                if place < len(names):
                    continue
                if parent is None:
                    names.append(b"_ENV")
                elif not upvalue.in_stack and upvalue.index < len(parent.upvalue_names):
                    names.append(parent.upvalue_names[upvalue.index])
                else:
                    names.append(b"up%d_%d" % (depth, place))
            proto.upvalue_names = names
            named = True
        for child in proto.protos:
            visit(child, proto, depth + 1)

    visit(chunk.main, None, 0)
    return named


# Gives `target` the code, constants, upvalues and debug information of `source`, and leaves the functions nested in `target` as they are.
# The function nested in each one must be the same in number, since the instructions of `source` refer to them by position.
def copy_body(target: Proto, source: Proto) -> None:
    if len(target.protos) != len(source.protos):
        raise BytecodeError("the two functions nest a different number of functions")
    for name in ("line_defined", "last_line_defined", "num_params", "is_vararg", "max_stack", "code", "constants", "upvalues",
                 "line_info", "abs_line_info", "local_vars", "upvalue_names"):
        setattr(target, name, getattr(source, name))
