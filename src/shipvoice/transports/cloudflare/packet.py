"""Cloudflare WebSocket adapter packet framing.

Each binary WebSocket message is a protobuf ``Packet``:

    message Packet {
      uint32 sequenceNumber = 1;
      uint32 timestamp = 2;
      bytes payload = 5;
    }

The message is tiny, so it is encoded by hand instead of shipping generated code.
"""

from __future__ import annotations

from dataclasses import dataclass

_VARINT = 0
_LEN = 2


@dataclass(frozen=True)
class Packet:
    payload: bytes
    sequence_number: int = 0
    timestamp: int = 0


def _write_varint(out: bytearray, value: int) -> None:
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return


def _read_varint(data: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise ValueError("truncated varint")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            raise ValueError("varint too long")


def encode(packet: Packet) -> bytes:
    out = bytearray()
    if packet.sequence_number:
        out.append((1 << 3) | _VARINT)
        _write_varint(out, packet.sequence_number)
    if packet.timestamp:
        out.append((2 << 3) | _VARINT)
        _write_varint(out, packet.timestamp)
    out.append((5 << 3) | _LEN)
    _write_varint(out, len(packet.payload))
    out += packet.payload
    return bytes(out)


def decode(data: bytes) -> Packet:
    pos = 0
    seq = 0
    ts = 0
    payload = b""
    while pos < len(data):
        key, pos = _read_varint(data, pos)
        field, wire = key >> 3, key & 0x7
        if wire == _VARINT:
            value, pos = _read_varint(data, pos)
            if field == 1:
                seq = value
            elif field == 2:
                ts = value
        elif wire == _LEN:
            length, pos = _read_varint(data, pos)
            if pos + length > len(data):
                raise ValueError("truncated field")
            chunk = data[pos : pos + length]
            pos += length
            if field == 5:
                payload = bytes(chunk)
        elif wire == 5:  # 32-bit, skip
            pos += 4
        elif wire == 1:  # 64-bit, skip
            pos += 8
        else:
            raise ValueError(f"unsupported wire type {wire}")
    return Packet(payload=payload, sequence_number=seq, timestamp=ts)
