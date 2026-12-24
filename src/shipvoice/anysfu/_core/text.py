"""Captions out and chat in, for any transport, the way RoomIO does them in a LiveKit room.

In a LiveKit room, RoomIO sends the agent's and the user's words to the frontend on the
``lk.transcription`` text stream and hands ``lk.chat`` messages to the session. Here a
``CallText`` does the same over a plain channel the transport owns (the Cloudflare
transport uses a WebSocket from the browser page):

- out: ``{"type": "transcription", "id", "role": "user"|"agent", "text", "final"}`` as the
  words come (``text`` is the segment so far; one ``id`` per segment, as LiveKit's
  ``lk.segment_id``), the agent's timed to its speech with LiveKit's TranscriptSynchronizer;
  ``{"type": "state", "state"}`` when the agent starts listening, thinking or speaking;
  ``{"type": "chat", "role": "user", "text"}`` echoing each chat message it handled.
- in: ``receive_chat(text)``: the session handles it as RoomIO handles ``lk.chat``, through
  ``room_options.text_input``'s callback (by default: interrupt, then reply to the text).

The session runs on its job's event loop, the channel on the transport's; this class moves
events between the two.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from collections.abc import AsyncIterator
from typing import Any

from livekit.agents import AgentSession
from livekit.agents.voice import io
from livekit.agents.voice.room_io import RoomOptions, TextInputEvent
from livekit.agents.voice.transcription import TranscriptSynchronizer

logger = logging.getLogger("shipvoice.anysfu.text")

_DONE = object()


def _segment_id() -> str:
    return "SG_" + secrets.token_hex(6)


class _CaptionOutput(io.TextOutput):
    """The agent's words, segment by segment (``capture_text`` deltas, ``flush`` ends one)."""

    def __init__(self, text: CallText) -> None:
        super().__init__(label="AnySFUCaptions", next_in_chain=None)
        self._text = text
        self._id: str | None = None
        self._words = ""

    async def capture_text(self, text: str) -> None:
        if self._id is None:
            self._id, self._words = _segment_id(), ""
        self._words += text
        self._text.emit(
            {
                "type": "transcription",
                "id": self._id,
                "role": "agent",
                "text": self._words,
                "final": False,
            }
        )

    def flush(self) -> None:
        if self._id is None:
            return
        self._text.emit(
            {
                "type": "transcription",
                "id": self._id,
                "role": "agent",
                "text": self._words,
                "final": True,
            }
        )
        self._id, self._words = None, ""


class CallText:
    """One call's captions and chat. Create it on the transport's event loop."""

    def __init__(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._subscribers: set[asyncio.Queue[Any]] = set()
        self._session: AgentSession | None = None
        self._session_loop: asyncio.AbstractEventLoop | None = None
        self._text_input_cb: Any = None
        self._user_id: str | None = None
        self._sync: TranscriptSynchronizer | None = None

    # -- the channel side (transport loop) ---------------------------------------------------

    def emit(self, event: dict[str, Any]) -> None:
        """Send ``event`` to every subscriber. Thread-safe."""
        try:
            same = asyncio.get_running_loop() is self._loop
        except RuntimeError:
            same = False
        if not same:
            if not self._loop.is_closed():
                self._loop.call_soon_threadsafe(self.emit, event)
            return
        for q in list(self._subscribers):
            q.put_nowait(event)

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        """Events for one subscriber (a page), from now until ``close``."""
        q: asyncio.Queue[Any] = asyncio.Queue()
        self._subscribers.add(q)
        try:
            while (event := await q.get()) is not _DONE:
                yield event
        finally:
            self._subscribers.discard(q)

    def close(self) -> None:
        for q in list(self._subscribers):
            q.put_nowait(_DONE)

    def receive_chat(self, text: str) -> bool:
        """A chat message from the user. False if no session is listening for text."""
        text = text.strip()
        session, loop, cb = self._session, self._session_loop, self._text_input_cb
        if (
            not text
            or session is None
            or loop is None
            or cb is None
            or loop.is_closed()
        ):
            return False
        self.emit({"type": "chat", "role": "user", "text": text})

        async def handle() -> None:
            try:
                result = cb(session, TextInputEvent(text=text))
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                logger.warning("failed to handle chat text", exc_info=True)

        asyncio.run_coroutine_threadsafe(handle(), loop)
        return True

    # -- the session side (job loop) ---------------------------------------------------------

    def attach(self, session: AgentSession, options: RoomOptions | None = None) -> None:
        """Wire captions, state and chat into ``session``, as ``options`` asks (RoomIO's
        defaults when None). Call it after the audio output is set, on the session's loop."""
        options = options or RoomOptions()
        self._session = session
        self._session_loop = asyncio.get_running_loop()
        text_in = options.get_text_input_options()
        self._text_input_cb = text_in.text_input_cb if text_in is not None else None

        text_out = options.get_text_output_options()
        if text_out is not None:
            captions = _CaptionOutput(self)
            audio = session.output.audio
            if text_out.sync_transcription is not False and audio is not None:
                self._sync = TranscriptSynchronizer(
                    next_in_chain_audio=audio,
                    next_in_chain_text=captions,
                    speed=text_out.transcription_speed_factor,
                )
                session.output.audio = self._sync.audio_output
                session.output.transcription = self._sync.text_output
            else:
                session.output.transcription = captions
            session.on("user_input_transcribed", self._on_user_transcribed)

        session.on("agent_state_changed", self._on_state)
        session.on("close", self._on_close)

    def _on_user_transcribed(self, ev: Any) -> None:
        if self._user_id is None:
            self._user_id = _segment_id()
        self.emit(
            {
                "type": "transcription",
                "id": self._user_id,
                "role": "user",
                "text": ev.transcript,
                "final": bool(ev.is_final),
            }
        )
        if ev.is_final:
            self._user_id = None

    def _on_state(self, ev: Any) -> None:
        self.emit({"type": "state", "state": str(ev.new_state)})

    def _on_close(self, _ev: Any) -> None:
        self._session = None
        if self._sync is not None:
            sync, self._sync = self._sync, None
            task = asyncio.ensure_future(sync.aclose())
            task.add_done_callback(lambda t: t.cancelled() or t.exception())
        with contextlib.suppress(Exception):
            self.emit({"type": "state", "state": "closed"})
