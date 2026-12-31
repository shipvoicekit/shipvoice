"""The caller's video for a LiveKit Agents ``AgentSession``, from JPEG frames.

In a LiveKit room, RoomIO fills ``session.input.video`` when ``room_options`` turns video
input on, and the session forwards the frames to a realtime model (Gemini Live, OpenAI
realtime). ``JpegVideoInput`` fills the same slot from JPEG frames a transport receives
(Cloudflare's WebSocket adapter sends a video track as JPEG, about one frame a second).

It keeps only the newest frame: a model that reads slower than frames arrive sees the
latest picture, never a backlog. ``latest_frame(session)`` returns that frame for agents
that are not realtime models, for example to attach it to the user's next turn.

Decoding JPEG needs Pillow: ``pip install "shipvoice[cloudflare]"``.
"""

from __future__ import annotations

import asyncio
import io as _io
import logging
from typing import Any

from livekit import rtc
from livekit.agents.voice import io

from .stats import InboundStats

logger = logging.getLogger("shipvoice.anysfu.video")

# The largest caller frame decoded, in pixels (1920x1080); larger frames are dropped.
MAX_VIDEO_PIXELS = 1920 * 1080


def decode_jpeg(data: bytes) -> rtc.VideoFrame:
    """A JPEG image as an RGBA ``rtc.VideoFrame``. Raises ValueError for another format
    or a frame over MAX_VIDEO_PIXELS, before decoding it."""
    try:
        from PIL import Image
    except ImportError as e:  # pragma: no cover - depends on the install
        raise RuntimeError(
            'video needs Pillow: pip install "shipvoice[cloudflare]"'
        ) from e
    with Image.open(_io.BytesIO(data), formats=["JPEG"]) as img:
        width, height = img.size
        if width * height > MAX_VIDEO_PIXELS:
            raise ValueError(f"video frame {width}x{height} is over the size limit")
        rgba = img.convert("RGBA")
        return rtc.VideoFrame(
            rgba.width, rgba.height, rtc.VideoBufferType.RGBA, rgba.tobytes()
        )


class JpegVideoInput(io.VideoInput):
    """Caller video: JPEG frames pushed by a connector, newest first."""

    def __init__(
        self, *, label: str = "AnySFU", stats: InboundStats | None = None
    ) -> None:
        super().__init__(label=label)
        self.stats = stats
        self.frames = 0
        self.latest: rtc.VideoFrame | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._new = asyncio.Event()
        self._closed = False
        self._warned = False

    def start(self) -> None:
        """Hand frames to the session from now on. Call it on the session's loop."""
        self._loop = asyncio.get_running_loop()
        self._new = asyncio.Event()
        if self.latest is not None:
            self._new.set()

    def push_jpeg(self, data: bytes) -> None:
        """One JPEG frame from the SFU. Any thread."""
        if self._closed or not data:
            return
        try:
            frame = decode_jpeg(data)
        except RuntimeError:
            if not self._warned:
                self._warned = True
                logger.warning(
                    'video frames dropped: pip install "shipvoice[cloudflare]"'
                )
            return
        except Exception:
            logger.debug("bad JPEG frame dropped", exc_info=True)
            return
        self.latest = frame
        self.frames += 1
        self._wake()

    def _wake(self) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            same = asyncio.get_running_loop() is loop
        except RuntimeError:
            same = False
        if same:
            self._new.set()
        else:
            loop.call_soon_threadsafe(self._new.set)

    def close(self) -> None:
        self._closed = True
        self._wake()

    async def __anext__(self) -> rtc.VideoFrame:
        while True:
            if self._closed:
                raise StopAsyncIteration
            await self._new.wait()
            self._new.clear()
            if self._closed:
                raise StopAsyncIteration
            if self.latest is not None:
                return self.latest


def latest_frame(session: Any) -> rtc.VideoFrame | None:
    """The newest frame of the caller's video in ``session``, or None.

    Works whether or not ``room_options`` turns video input on. LiveKit only forwards video
    to realtime models, so other agents attach this frame themselves: see
    :func:`with_latest_frame`.
    """
    src = getattr(session, "_any_sfu_video", None) or session.input.video
    while src is not None:
        if isinstance(src, JpegVideoInput):
            return src.latest
        src = src.source
    return None


EARLIER_FRAME = "[earlier frame removed]"


def with_latest_frame(
    chat_ctx: Any,
    frame: rtc.VideoFrame | None,
    *,
    max_size: int | None = 768,
    detail: str = "auto",
) -> Any:
    """A copy of ``chat_ctx`` for one LLM call, with ``frame`` on the last user message.

    Call it in ``Agent.llm_node``, which runs before every reply, spoken or typed::

        def llm_node(self, chat_ctx, tools, model_settings):
            chat_ctx = with_latest_frame(chat_ctx, latest_frame(self.session))
            return Agent.default.llm_node(self, chat_ctx, tools, model_settings)

    Only one picture goes to the LLM per reply, so tokens grow with replies, not with
    seconds of video. Pictures already in earlier messages (say, added by your own code)
    become the text ``"[earlier frame removed]"`` in the copy; the session's history is
    never changed. ``max_size`` scales the frame to fit that many pixels on its longer
    side (None: as it came). ``detail`` goes to the provider: OpenAI takes ``"low"``,
    ``"high"`` or ``"auto"``.
    """
    from livekit.agents import llm

    chat_ctx = chat_ctx.copy()
    items = chat_ctx.items
    last_user = next(
        (i for i in reversed(range(len(items))) if _is_user_message(items[i])), None
    )
    for i, item in enumerate(items):
        if i == last_user or not _is_user_message(item):
            continue
        if any(isinstance(c, llm.ImageContent) for c in item.content):
            content = [
                EARLIER_FRAME if isinstance(c, llm.ImageContent) else c
                for c in item.content
            ]
            items[i] = item.model_copy(update={"content": content})
    if frame is not None and last_user is not None:
        msg = items[last_user]
        box = (
            max_size if max_size and max(frame.width, frame.height) > max_size else None
        )
        image = llm.ImageContent(
            image=frame,
            inference_width=box,  # with height, a box the frame is scaled to fit
            inference_height=box,
            inference_detail=detail,  # type: ignore[arg-type]
        )
        items[last_user] = msg.model_copy(update={"content": [*msg.content, image]})
    return chat_ctx


def _is_user_message(item: Any) -> bool:
    return (
        getattr(item, "type", None) == "message"
        and getattr(item, "role", None) == "user"
    )
