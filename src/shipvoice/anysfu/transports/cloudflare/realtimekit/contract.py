"""What Python and an engine say to each other, over the engine's stdin and stdout.

Every frame is ``[type: 1 byte][length: 4 bytes, big endian][payload]``.

Type 1 is JSON. Commands, to the engine::

    {"type": "join", "token"}      join the meeting with this participant token
    {"type": "clear"}              drop the agent audio not yet played (an interruption)
    {"type": "chat", "text"}       send a chat message
    {"type": "leave"}              leave, then exit

Events, from it::

    {"type": "ready"}                       the engine runs; send "join"
    {"type": "waiting"}                     in the waiting room, until a host lets it in
    {"type": "joined", "id", "name"}        in the meeting, as this participant (again after
                                            a reconnect)
    {"type": "disconnected"}                the network dropped; the SDK is reconnecting
    {"type": "person_joined", "id", "name"}  never another seat of this same agent
    {"type": "person_left", "id"}
    {"type": "muted", "id"}                 no more audio from this person for now
    {"type": "chat", "id", "name", "text"}
    {"type": "silenced", "on"}              a host muted the agent (or it may speak again)
    {"type": "alive"}                       every second, whatever else happens
    {"type": "played", "samples"}           agent audio played (or cleared) since the start
    {"type": "log", "message"}
    {"type": "error", "message"}            something failed; "left" follows
    {"type": "left", "reason"}              out of the meeting for good; the engine exits

Type 2 is audio, 48 kHz mono s16le. To the engine it is the agent's voice, 20 ms at a time.
From it, each frame is one person's 10 ms: ``[id length: 1 byte][id][pcm]``.
"""

from __future__ import annotations

import json
import struct
from typing import Any

JSON_FRAME = 1
AUDIO_FRAME = 2
HEADER = struct.Struct(">BI")


def encode_command(command: dict[str, Any]) -> bytes:
    payload = json.dumps(command).encode()
    return HEADER.pack(JSON_FRAME, len(payload)) + payload


def encode_audio(pcm: bytes) -> bytes:
    return HEADER.pack(AUDIO_FRAME, len(pcm)) + pcm


def decode_person_audio(payload: bytes) -> tuple[str, bytes]:
    end = 1 + payload[0]
    return payload[1:end].decode(), payload[end:]
