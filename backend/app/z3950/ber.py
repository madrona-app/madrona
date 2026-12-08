"""BER, the encoding Z39.50 speaks: tag, length, value.

Only what Z39.50 needs, written here so the server and the client depend on
nothing: definite lengths (short and long form), tags of any number in the
four classes, primitive and constructed values; and the value types the
protocol uses: INTEGER, BOOLEAN, OCTET STRING and the character strings,
BIT STRING, OBJECT IDENTIFIER, NULL.

An indefinite length is refused unless asked for: the clients the server
answers (YAZ and those built on it) send definite ones, but some library
systems the client asks (app/z3950/client.py) answer with indefinite ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field

UNIVERSAL, APPLICATION, CONTEXT, PRIVATE = 0x00, 0x40, 0x80, 0xC0

# Universal tags.
BOOLEAN, INTEGER, BIT_STRING, OCTET_STRING, NULL, OID, EXTERNAL = 1, 2, 3, 4, 5, 6, 8
SEQUENCE, VISIBLE_STRING, GENERAL_STRING = 16, 26, 27


class BerError(ValueError):
    """Bytes that aren't BER, or not the BER expected."""


class Incomplete(BerError):
    """An element whose header hasn't all arrived yet."""


@dataclass
class Node:
    """One decoded element: its class, tag number, whether constructed, and
    its raw value or children."""
    cls: int
    tag: int
    constructed: bool
    value: bytes = b""
    children: list[Node] = field(default_factory=list)

    def find(self, cls: int, tag: int) -> Node | None:
        return next((c for c in self.children if c.cls == cls and c.tag == tag), None)

    def ctx(self, tag: int) -> Node | None:
        """The child with context tag ``tag``."""
        return self.find(CONTEXT, tag)

    def int(self) -> int:
        return int.from_bytes(self.value, "big", signed=True) if self.value else 0

    def bool(self) -> bool:
        return any(self.value)

    def text(self) -> str:
        return self.value.decode("utf-8", errors="replace")

    def oid(self) -> str:
        return decode_oid(self.value)


def _tag_header(cls: int, tag: int, constructed: bool) -> bytes:
    first = cls | (0x20 if constructed else 0)
    if tag < 31:
        return bytes([first | tag])
    parts = [tag & 0x7F]
    tag >>= 7
    while tag:
        parts.append(0x80 | (tag & 0x7F))
        tag >>= 7
    return bytes([first | 0x1F, *reversed(parts)])


def _length(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    body = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(body)]) + body


def tlv(cls: int, tag: int, value: bytes, constructed: bool = False) -> bytes:
    return _tag_header(cls, tag, constructed) + _length(len(value)) + value


def constructed(cls: int, tag: int, *parts: bytes) -> bytes:
    return tlv(cls, tag, b"".join(p for p in parts if p), constructed=True)


def encode_int(n: int) -> bytes:
    length = max(1, (n + (n < 0)).bit_length() // 8 + 1)
    return n.to_bytes(length, "big", signed=True)


def encode_oid(dotted: str) -> bytes:
    arcs = [int(x) for x in dotted.split(".")]
    out = bytearray()
    for arc in [40 * arcs[0] + arcs[1], *arcs[2:]]:
        chunk = [arc & 0x7F]
        arc >>= 7
        while arc:
            chunk.append(0x80 | (arc & 0x7F))
            arc >>= 7
        out.extend(reversed(chunk))
    return bytes(out)


def decode_oid(value: bytes) -> str:
    arcs, n = [], 0
    for byte in value:
        n = (n << 7) | (byte & 0x7F)
        if not byte & 0x80:
            arcs.append(n)
            n = 0
    if not arcs:
        return ""
    first = min(arcs[0] // 40, 2)
    return ".".join(str(a) for a in [first, arcs[0] - 40 * first, *arcs[1:]])


def encode_bits(bits: list[int], size: int) -> bytes:
    """A BIT STRING of ``size`` bits with ``bits`` (positions from 0) set."""
    data = bytearray((size + 7) // 8)
    for b in bits:
        data[b // 8] |= 0x80 >> (b % 8)
    unused = (8 - size % 8) % 8
    return bytes([unused]) + bytes(data)


def decode_bits(value: bytes) -> set[int]:
    if not value:
        return set()
    data = value[1:]
    return {i * 8 + j for i, byte in enumerate(data) for j in range(8) if byte & (0x80 >> j)}


# Helpers for building the protocol's values.

def ctx_int(tag: int, n: int) -> bytes:
    return tlv(CONTEXT, tag, encode_int(n))


def ctx_bool(tag: int, value: bool) -> bytes:
    return tlv(CONTEXT, tag, b"\xff" if value else b"\x00")


def ctx_text(tag: int, text: str) -> bytes:
    return tlv(CONTEXT, tag, text.encode("utf-8"))


def ctx_oid(tag: int, dotted: str) -> bytes:
    return tlv(CONTEXT, tag, encode_oid(dotted))


def uni_oid(dotted: str) -> bytes:
    return tlv(UNIVERSAL, OID, encode_oid(dotted))


def uni_int(n: int) -> bytes:
    return tlv(UNIVERSAL, INTEGER, encode_int(n))


# ---------------------------------------------------------------------------
# Decoding
# ---------------------------------------------------------------------------

def header(data: bytes, pos: int = 0, *, indefinite: bool = False) -> tuple[int, int, bool, int, int | None]:
    """The element at ``pos``: (class, tag, constructed, where its value
    starts, its length). Raises BerError if the header isn't all there.

    With ``indefinite``, a constructed element may say only where its value
    ends (two zero bytes after its last child): its length is then None."""
    if pos >= len(data):
        raise Incomplete("No element")
    first = data[pos]
    cls, is_constructed, tag = first & 0xC0, bool(first & 0x20), first & 0x1F
    pos += 1
    if tag == 0x1F:
        tag = 0
        while True:
            if pos >= len(data):
                raise Incomplete("A tag is cut short")
            byte = data[pos]
            pos += 1
            tag = (tag << 7) | (byte & 0x7F)
            if not byte & 0x80:
                break
            if tag > 1 << 28:
                raise BerError("A tag is too large")
    if pos >= len(data):
        raise Incomplete("A length is missing")
    first_len = data[pos]
    pos += 1
    if first_len < 0x80:
        return cls, tag, is_constructed, pos, first_len
    count = first_len & 0x7F
    if count == 0:
        if indefinite and is_constructed:
            return cls, tag, is_constructed, pos, None
        raise BerError("Indefinite lengths are not supported")
    if count > 4:
        raise BerError("A length is too large")
    if pos + count > len(data):
        raise Incomplete("A length is cut short")
    return cls, tag, is_constructed, pos + count, int.from_bytes(data[pos:pos + count], "big")


def element_size(data: bytes) -> int | None:
    """How many bytes the element at the start of ``data`` takes, or None
    if not enough has arrived to say. BerError if it can't be BER."""
    try:
        _, _, _, start, length = header(data)
    except Incomplete:
        return None
    return start + length


def _extent(data: bytes, pos: int, depth: int = 0) -> int:
    """Where the element at ``pos`` ends, whichever way it gives its length.
    Incomplete if it hasn't all arrived."""
    if depth > 64:
        raise BerError("Nested too deeply")
    _, _, _, start, length = header(data, pos, indefinite=True)
    if length is not None:
        return start + length
    at = start
    while data[at:at + 2] != b"\x00\x00":
        if at >= len(data) or len(data) - at < 2:
            raise Incomplete("An element hasn't all arrived")
        at = _extent(data, at, depth + 1)
        if at > len(data):
            raise Incomplete("An element hasn't all arrived")
    return at + 2


def answer_size(data: bytes) -> int | None:
    """``element_size``, for an element that may have indefinite lengths."""
    try:
        return _extent(data, 0)
    except Incomplete:
        return None


def decode(data: bytes, pos: int = 0, end: int | None = None, depth: int = 0, *,
           indefinite: bool = False) -> tuple[Node, int]:
    """The element at ``pos``, and where the next one starts."""
    if depth > 64:
        raise BerError("Nested too deeply")
    end = len(data) if end is None else end
    cls, tag, is_constructed, start, length = header(data, pos, indefinite=indefinite)
    node = Node(cls, tag, is_constructed)
    if length is None:
        at = start
        while data[at:min(at + 2, end)] != b"\x00\x00":
            if at >= end:
                raise BerError("An element runs past its end")
            child, at = decode(data, at, end, depth + 1, indefinite=True)
            node.children.append(child)
        return node, at + 2
    stop = start + length
    if stop > end:
        raise BerError("An element runs past its end")
    if is_constructed:
        at = start
        while at < stop:
            child, at = decode(data, at, stop, depth + 1, indefinite=indefinite)
            node.children.append(child)
    else:
        node.value = data[start:stop]
    return node, stop


def decode_all(data: bytes, *, indefinite: bool = False) -> Node:
    node, end = decode(data, indefinite=indefinite)
    if end != len(data):
        raise BerError("Bytes after the element")
    return node
