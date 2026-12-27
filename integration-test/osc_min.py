"""Minimal OSC 1.0 codec (stdlib only) for the integration test harness."""

import struct
from typing import Any, List, Tuple

BUNDLE_TAG = b"#bundle\x00"
INT32_MIN, INT32_MAX = -(2**31), 2**31 - 1

Message = Tuple[str, List[Any]]


def _pad(raw: bytes) -> bytes:
    return raw + b"\x00" * (4 - len(raw) % 4)


def _encode_string(value: str) -> bytes:
    return _pad(value.encode("utf-8"))


def encode_message(address: str, args: List[Any] = ()) -> bytes:
    tags = ","
    payload = b""
    for arg in args:
        if isinstance(arg, bool):
            tags += "T" if arg else "F"
        elif isinstance(arg, int):
            if INT32_MIN <= arg <= INT32_MAX:
                tags += "i"
                payload += struct.pack(">i", arg)
            else:
                tags += "h"
                payload += struct.pack(">q", arg)
        elif isinstance(arg, float):
            tags += "f"
            payload += struct.pack(">f", arg)
        elif isinstance(arg, str):
            tags += "s"
            payload += _encode_string(arg)
        else:
            raise TypeError(f"Unsupported OSC argument type: {type(arg).__name__}")
    return _encode_string(address) + _encode_string(tags) + payload


def _read_string(data: bytes, offset: int) -> Tuple[str, int]:
    end = data.find(b"\x00", offset)
    if end == -1:
        raise ValueError("Unterminated OSC string")
    text = data[offset:end].decode("utf-8")
    return text, (end + 4) // 4 * 4


def _unpack(fmt: str, data: bytes, offset: int) -> Tuple[Any, int]:
    size = struct.calcsize(fmt)
    if offset + size > len(data):
        raise ValueError("Truncated OSC packet")
    return struct.unpack_from(fmt, data, offset)[0], offset + size


def _decode_message(data: bytes) -> Message:
    address, offset = _read_string(data, 0)
    if not address.startswith("/"):
        raise ValueError(f"Invalid OSC address: {address!r}")
    if offset >= len(data):
        return address, []

    tags, offset = _read_string(data, offset)
    if not tags.startswith(","):
        raise ValueError("Missing OSC type tag string")

    args: List[Any] = []
    for tag in tags[1:]:
        if tag == "i":
            value, offset = _unpack(">i", data, offset)
        elif tag == "f":
            value, offset = _unpack(">f", data, offset)
        elif tag == "h":
            value, offset = _unpack(">q", data, offset)
        elif tag == "d":
            value, offset = _unpack(">d", data, offset)
        elif tag == "s":
            value, offset = _read_string(data, offset)
        elif tag == "T":
            value = True
        elif tag == "F":
            value = False
        elif tag == "N":
            value = None
        else:
            raise ValueError(f"Unsupported OSC type tag: {tag!r}")
        args.append(value)
    return address, args


def decode_packet(data: bytes) -> List[Message]:
    """Decode a message or a (possibly nested) bundle into a flat message list."""
    if data.startswith(BUNDLE_TAG):
        messages: List[Message] = []
        offset = len(BUNDLE_TAG) + 8
        while offset < len(data):
            size, offset = _unpack(">i", data, offset)
            if size < 0 or offset + size > len(data):
                raise ValueError("Invalid OSC bundle element size")
            messages.extend(decode_packet(data[offset:offset + size]))
            offset += size
        return messages
    return [_decode_message(data)]
