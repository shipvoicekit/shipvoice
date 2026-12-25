"""Everyone in a meeting as one voice, for the agent to hear.

Each person's audio arrives on its own, 10 ms at a time. ``Mixer`` adds up the pieces that
belong together and hands on one stream. It has no timer: a piece goes out when everyone
who is sending has one, so one person alone passes straight through. Someone whose audio
stops arriving holds the others up for ``MAX_WAIT_S`` once, and is then left out until
their audio is back.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

import numpy as np

MAX_WAIT_S = 0.06


class Mixer:
    def __init__(
        self,
        emit: Callable[[bytes], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._emit = emit
        self._clock = clock
        self._queues: dict[str, deque[tuple[float, bytes]]] = {}
        self._late: set[str] = set()

    def push(self, person: str, pcm: bytes) -> None:
        now = self._clock()
        self._queues.setdefault(person, deque()).append((now, pcm))
        self._late.discard(person)
        self._mix(now)

    def remove(self, person: str) -> bool:
        """This person's audio stopped. True if nobody else is sending."""
        self._queues.pop(person, None)
        self._late.discard(person)
        self._mix(self._clock())
        return not self._queues

    def _mix(self, now: float) -> None:
        while True:
            heads = {p: q[0][0] for p, q in self._queues.items() if q}
            if not heads:
                return
            missing = self._queues.keys() - heads.keys() - self._late
            if missing:
                if now - min(heads.values()) < MAX_WAIT_S:
                    return
                self._late |= missing
            self._emit(_add([self._queues[p].popleft()[1] for p in heads]))


def _add(pieces: list[bytes]) -> bytes:
    if len(pieces) == 1:
        return pieces[0]
    total = np.zeros(max(len(p) for p in pieces) // 2, dtype=np.int32)
    for piece in pieces:
        samples = np.frombuffer(piece, dtype="<i2")
        total[: samples.size] += samples
    return np.clip(total, -32768, 32767).astype("<i2").tobytes()
