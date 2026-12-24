"""Per-call numbers: what the transport adds, and LiveKit Agents' own per-turn latency.

Turn metrics come from LiveKit Agents (``ChatMessage.metrics`` on ``conversation_item_added``),
so they mean the same as on a LiveKit server. Bridge metrics are ours: how evenly caller audio
arrives from the SFU, and whether agent audio leaves on time.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field
from typing import Any


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[int(q) - 1]


def _ms(v: float | None) -> float | None:
    return None if v is None else round(v * 1000, 1)


@dataclass
class InboundStats:
    """Caller audio arriving from the SFU."""

    packets: int = 0
    audio_seconds: float = 0.0
    seq_gaps: int = 0  # packets missing by sequence number
    max_gap_s: float = 0.0  # longest silence between two packets
    jitter_s: float = 0.0  # RFC 3550 style smoothed inter-arrival jitter
    _last_arrival: float | None = None
    _last_seq: int | None = None
    _last_duration: float = 0.0

    def on_packet(self, seq: int, duration: float, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        if self._last_arrival is not None:
            gap = now - self._last_arrival
            self.max_gap_s = max(self.max_gap_s, gap)
            d = abs(gap - self._last_duration)
            self.jitter_s += (d - self.jitter_s) / 16
        if self._last_seq is not None and seq and seq > self._last_seq + 1:
            self.seq_gaps += seq - self._last_seq - 1
        self._last_arrival = now
        self._last_seq = seq or self._last_seq
        self._last_duration = duration
        self.packets += 1
        self.audio_seconds += duration

    def as_dict(self) -> dict[str, Any]:
        return {
            "packets": self.packets,
            "audio_s": round(self.audio_seconds, 2),
            "missing_packets": self.seq_gaps,
            "jitter_ms": _ms(self.jitter_s),
            "max_gap_ms": _ms(self.max_gap_s),
        }


@dataclass
class OutboundStats:
    """Agent audio leaving for the SFU."""

    frames: int = 0
    late_frames: int = 0  # sent after the SFU would have run out of buffered audio
    interruptions: int = 0
    send_ms: list[float] = field(default_factory=list)  # time spent in ws send

    def on_frame(self, lateness_s: float, send_s: float) -> None:
        self.frames += 1
        if lateness_s > 0.01:  # 10 ms of slack for scheduling noise
            self.late_frames += 1
        if len(self.send_ms) < 20000:
            self.send_ms.append(send_s * 1000)

    def as_dict(self) -> dict[str, Any]:
        return {
            "frames": self.frames,
            "audio_s": round(self.frames * 0.02, 2),
            "late_frames": self.late_frames,
            "interruptions": self.interruptions,
            "send_p95_ms": None
            if not self.send_ms
            else round(_pct(self.send_ms, 95) or 0.0, 2),
        }


TURN_KEYS = (
    "e2e_latency",
    "end_of_turn_delay",
    "transcription_delay",
    "llm_node_ttft",
    "tts_node_ttfb",
)


@dataclass
class TurnStats:
    turns: list[dict[str, Any]] = field(default_factory=list)
    _pending_user: dict[str, float] = field(default_factory=dict)

    def on_message(self, role: str, metrics: dict[str, Any], text: str) -> None:
        if role == "user":
            self._pending_user = {
                k: metrics[k]
                for k in ("end_of_turn_delay", "transcription_delay")
                if k in metrics
            }
            return
        if role != "assistant":
            return
        turn = {**self._pending_user}
        for k in ("e2e_latency", "llm_node_ttft", "tts_node_ttfb"):
            if k in metrics:
                turn[k] = metrics[k]
        self._pending_user = {}
        if turn:
            turn["text"] = text[:80]
            self.turns.append(turn)

    def as_dict(self) -> dict[str, Any]:
        summary = {}
        for k in TURN_KEYS:
            vals = [t[k] for t in self.turns if isinstance(t.get(k), (int, float))]
            summary[k] = {"p50_ms": _ms(_pct(vals, 50)), "p95_ms": _ms(_pct(vals, 95))}
        return {
            "count": len(self.turns),
            "summary": summary,
            "turns": [
                {k: (_ms(v) if k != "text" else v) for k, v in t.items()}
                for t in self.turns[-20:]
            ],
        }


@dataclass
class CallStats:
    started_at: float = field(default_factory=time.time)
    inbound: InboundStats = field(default_factory=InboundStats)
    outbound: OutboundStats = field(default_factory=OutboundStats)
    turns: TurnStats = field(default_factory=TurnStats)

    def as_dict(self) -> dict[str, Any]:
        return {
            "duration_s": round(time.time() - self.started_at, 1),
            "inbound": self.inbound.as_dict(),
            "outbound": self.outbound.as_dict(),
            "turns": self.turns.as_dict(),
        }
