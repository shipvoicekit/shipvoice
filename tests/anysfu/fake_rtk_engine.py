"""Stands in for an engine: speaks the contract on stdin and stdout, and its behaviour is
driven by the chat messages Python sends (``send_chat``), one word each.

    python fake_rtk_engine.py [person ...]     these people are there from the start
"""

import json
import struct
import sys
import threading
import time

HEADER = struct.Struct(">BI")
lock = threading.Lock()


def write(kind, payload):
    with lock:
        sys.stdout.buffer.write(HEADER.pack(kind, len(payload)) + payload)
        sys.stdout.buffer.flush()


def event(type, **fields):
    write(1, json.dumps({"type": type, **fields}).encode())


def audio(person, pcm):
    write(2, bytes([len(person)]) + person.encode() + pcm)


def read(n):
    data = sys.stdin.buffer.read(n)
    if len(data) < n:
        sys.exit(0)
    return data


played = 0
event("ready")
while True:
    kind, size = HEADER.unpack(read(HEADER.size))
    payload = read(size)
    if kind == 2:
        # everything the agent says comes back from the first person, and half of it has
        # "played" when the next arrives
        for at in range(0, len(payload), 960):
            audio("p-0", payload[at : at + 960])
        played += len(payload) // 2
        event("played", samples=played // 2)
        continue
    command = json.loads(payload)
    if command["type"] == "join":
        if command["token"] == "bad":
            event("error", message="Invalid auth token")
            event("left", reason="failed")
            sys.exit(0)
        event("joined", id="agent", name="Agent")
        for i, name in enumerate(sys.argv[1:]):
            event("person_joined", id=f"p-{i}", name=name)
    elif command["type"] == "clear":
        event("log", message="cleared")
    elif command["type"] == "leave":
        event("left", reason="left")
        sys.exit(0)
    elif command["type"] == "chat":
        word, _, arg = command["text"].partition(" ")
        if word == "arrive":
            event("person_joined", id="p-0", name=arg)
        elif word == "depart":
            event("person_left", id="p-0")
        elif word == "mute":
            event("muted", id="p-0")
        elif word == "say":
            event("chat", id="p-0", name="John Doe", text=arg)
        elif word == "end":
            event("left", reason="ended")
            sys.exit(0)
        elif word == "crash":
            sys.exit(1)
        elif word == "hang":
            time.sleep(3600)
