"""LocalRedactor: the redactor runs inside this process, as WebAssembly.

    from shipvoice.redact.local import LocalRedactor

    redactor = LocalRedactor()
    done = await redactor.redact(turns, names=["John Doe"])

The module ships in the wheel (``pip install "shipvoice[redact]"``) and runs in
wasmtime. It is written in Blood and imports only three functions: read its
input, write its output, and exit. This file gives it those three and nothing
else, so it has no way to open a file, a socket or a clock. The transcript goes
in and out through memory and never touches the disk.
"""

from __future__ import annotations

import asyncio
import functools
import json
import struct
import threading
import time
from collections.abc import Iterable, Sequence
from importlib import resources
from typing import Any

import wasmtime

from shipvoice.redact import Redacted, Redaction, Redactor, Turn, name_list

WASI = "wasi_snapshot_preview1"
TICK = 0.05  # seconds between epoch ticks, the grain of the timeout
EBADF = 8


class RedactorFailed(RuntimeError):
    """The redactor stopped with an error, ran out of time or memory, or wrote
    something that is not a report. The message never holds transcript text."""


class _Exit(Exception):
    def __init__(self, code: int) -> None:
        self.code = code


@functools.cache
def _engine() -> tuple[wasmtime.Engine, wasmtime.Module]:
    """Compile the module once per process and start the clock that ends runs
    that take too long."""
    config = wasmtime.Config()
    config.epoch_interruption = True
    engine = wasmtime.Engine(config)
    wasm = resources.files("shipvoice.redact").joinpath("redact.wasm").read_bytes()
    module = wasmtime.Module(engine, wasm)

    def tick() -> None:
        while True:
            time.sleep(TICK)
            engine.increment_epoch()

    threading.Thread(target=tick, name="shipvoice-redact-clock", daemon=True).start()
    return engine, module


def run(payload: bytes, *, timeout: float, max_memory: int) -> bytes:
    """Run the module once on payload and return what it wrote to its output."""
    engine, module = _engine()
    store = wasmtime.Store(engine)
    store.set_limits(memory_size=max_memory)
    store.set_epoch_deadline(max(1, round(timeout / TICK)))
    pending = memoryview(payload)
    out = bytearray()
    err = bytearray()

    def memory(caller: wasmtime.Caller) -> wasmtime.Memory:
        found = caller.get("memory")
        assert isinstance(found, wasmtime.Memory)
        return found

    def iovecs(
        caller: wasmtime.Caller, mem: wasmtime.Memory, at: int, count: int
    ) -> list[tuple[int, int]]:
        raw = bytes(mem.read(caller, at, at + 8 * count))
        return [struct.unpack_from("<II", raw, 8 * k) for k in range(count)]

    def fd_read(caller: wasmtime.Caller, fd: int, iovs: int, n: int, nread: int) -> int:
        nonlocal pending
        if fd != 0:
            return EBADF
        mem = memory(caller)
        done = 0
        for ptr, length in iovecs(caller, mem, iovs, n):
            chunk = pending[:length]
            mem.write(caller, bytes(chunk), ptr)
            pending = pending[len(chunk) :]
            done += len(chunk)
            if len(chunk) < length:
                break
        mem.write(caller, struct.pack("<I", done), nread)
        return 0

    def fd_write(
        caller: wasmtime.Caller, fd: int, iovs: int, n: int, nwritten: int
    ) -> int:
        if fd not in (1, 2):
            return EBADF
        mem = memory(caller)
        sink = out if fd == 1 else err
        done = 0
        for ptr, length in iovecs(caller, mem, iovs, n):
            sink += mem.read(caller, ptr, ptr + length)
            done += length
        mem.write(caller, struct.pack("<I", done), nwritten)
        return 0

    def proc_exit(code: int) -> None:
        raise _Exit(code)

    i32 = wasmtime.ValType.i32()
    four = wasmtime.FuncType([i32, i32, i32, i32], [i32])
    linker = wasmtime.Linker(engine)
    linker.define_func(WASI, "fd_read", four, fd_read, access_caller=True)
    linker.define_func(WASI, "fd_write", four, fd_write, access_caller=True)
    linker.define_func(WASI, "proc_exit", wasmtime.FuncType([i32], []), proc_exit)

    code = 0
    try:
        start = linker.instantiate(store, module).exports(store)["_start"]
        assert isinstance(start, wasmtime.Func)
        start(store)
    except _Exit as stop:
        code = stop.code
    except wasmtime.Trap as trap:
        if trap.trap_code == wasmtime.TrapCode.INTERRUPT:
            raise RedactorFailed(f"the redactor took over {timeout}s") from None
        raise RedactorFailed("the redactor stopped with a fault") from None
    except wasmtime.WasmtimeError as error:
        cause = error.__cause__ or error.__context__
        if isinstance(cause, _Exit):
            code = cause.code
        else:
            raise RedactorFailed("the redactor could not run") from None
    if code != 0:
        # Its error output is one of its own fixed lines, never transcript text.
        message = err.decode(errors="replace").strip()[:200]
        raise RedactorFailed(f"the redactor exited with {code}: {message}")
    return bytes(out)


class LocalRedactor(Redactor):
    def __init__(
        self,
        *,
        keep_phones: bool = False,
        keep_emails: bool = False,
        keep_postal: bool = False,
        keep_addresses: bool = False,
        keep_unknown_numbers: bool = False,
        tags: bool = False,
        timeout: float = 30.0,
        max_memory: int = 256 * 1024 * 1024,
    ) -> None:
        """The keep_ options leave that kind readable. tags writes
        <redaction type="credit_card"/>, the form LiveKit Cloud's transcripts
        use, instead of [CARD]; labels in the report stay the same. A run is stopped after
        timeout seconds or if it asks for more than max_memory bytes."""
        self.keep = [
            kind
            for kind, on in (
                ("phones", keep_phones),
                ("emails", keep_emails),
                ("postal", keep_postal),
                ("addresses", keep_addresses),
                ("unknown_numbers", keep_unknown_numbers),
            )
            if on
        ]
        self.tags = tags
        self.timeout = timeout
        self.max_memory = max_memory

    async def redact(
        self, turns: Sequence[Turn], *, names: Iterable[str] | str = ()
    ) -> Redacted:
        if not turns:
            return Redacted(turns=[])
        # A lone surrogate cannot be sent as UTF-8; it becomes "?", and the
        # report's offsets are counted on these cleaned turns.
        turns = [
            Turn(t.speaker, t.text.encode(errors="replace").decode()) for t in turns
        ]
        payload = json.dumps(
            {
                "turns": [{"speaker": t.speaker, "text": t.text} for t in turns],
                "names": name_list(names),
                "keep": self.keep,
                "tags": self.tags,
            }
        ).encode()
        out = await asyncio.to_thread(
            run, payload, timeout=self.timeout, max_memory=self.max_memory
        )
        return report(out, turns)


def report(out: bytes, turns: Sequence[Turn]) -> Redacted:
    """Read the redactor's JSON report. Its offsets are bytes of UTF-8; they are
    turned into character offsets of the original turns here."""
    try:
        data: Any = json.loads(out)
        masked = [Turn(t["speaker"], t["text"]) for t in data["turns"]]
        raw = [
            (int(r["turn"]), str(r["label"]), int(r["start"]), int(r["end"]))
            for r in data["redactions"]
        ]
        counts = {str(c["label"]): int(c["count"]) for c in data["counts"]}
    except (ValueError, KeyError, TypeError) as error:
        raise RedactorFailed("the redactor's report could not be read") from error
    if len(masked) != len(turns):
        raise RedactorFailed("the redactor returned a different number of turns")
    redactions = []
    for turn, label, start, end in raw:
        if not 0 <= turn < len(turns):
            raise RedactorFailed("the redactor named a turn that is not there")
        source = turns[turn].text.encode()
        redactions.append(
            Redaction(
                turn=turn,
                label=label,
                start=len(source[:start].decode(errors="ignore")),
                end=len(source[:end].decode(errors="ignore")),
            )
        )
    return Redacted(turns=masked, redactions=redactions, counts=counts)


__all__ = ["LocalRedactor", "RedactorFailed", "report", "run"]
