"""Run an unchanged LiveKit ``AgentServer`` entrypoint once per SFU call.

LiveKit's ``AgentServer`` only starts a job when a LiveKit server dispatches one. Its console
mode shows the other way in: ``server.run(devmode=True, unregistered=True)`` starts the
server without registering anywhere, and ``server.simulate_job(..., fake_job=True)`` runs the
real entrypoint as a job whose room is a stand-in. ``CallRunner`` does that once per call,
naming the job's room after the call.

Inside the job, the entrypoint calls ``session.start(agent=..., room=ctx.room)`` as usual.
``CallRunner`` wraps ``AgentSession.start`` once: when the current job is one of its calls,
the wrapper points the session's audio at that call's transport and starts the session
without a room. Every other call to ``start`` goes to LiveKit's original unchanged.

Each call's job gets a stand-in room of its own (LiveKit's fake jobs would otherwise share
one). A call can bring a caller (``Caller``): before the entrypoint runs, that room's one
remote participant takes its identity, kind and attributes, so ``ctx.wait_for_participant()``
and ``participant.attributes`` read as they do on LiveKit (a phone caller is kind SIP with
``sip.phoneNumber``). The room's events work too: ``CallRunner.send_dtmf`` makes it emit
``sip_dtmf_received``.

A phone call can also bring a ``CallControl``: then the job's own phone controls act on that
call instead of doing nothing, as they do in a fake job. ``ctx.transfer_sip_participant``,
``ctx.add_sip_participant``, ``ctx.delete_room``, ``ctx.api.sip`` / ``ctx.api.room`` and
``ctx.room.local_participant.publish_dtmf`` go to the call's control, so LiveKit's own
transfer, outbound and hang-up code runs unchanged. A call can also set the job's metadata
(``ctx.job.metadata``), as a LiveKit dispatch does.

Jobs run on LiveKit's thread executor, each with its own event loop, so the transport's
audio classes hand PCM across loops (see ``PcmAudioInput`` / ``PcmAudioOutput``).

These are LiveKit internals; ``tests/test_livekit_internals.py`` fails if they change.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from livekit import api, rtc
from livekit.agents import AgentServer, AgentSession, JobContext, get_job_context
from livekit.agents.ipc.mock_room import create_mock_room
from livekit.agents.types import NOT_GIVEN
from livekit.agents.voice.room_io import RoomOptions
from livekit.agents.worker import JobExecutorType, ServerEnvOption

from shipvoice.autoscale._worker import CallReporter, enabled

from .capacity import Capacity
from .session import Transport, attach

logger = logging.getLogger("shipvoice.anysfu")

CLOSE_TIMEOUT_S = 15.0

# kwargs of AgentSession.start that only make sense with a LiveKit room
_ROOM_KWARGS = ("room", "room_options", "room_input_options", "room_output_options")


@dataclass
class Caller:
    """Who is on the other end of a call, as the job's remote participant shows it."""

    identity: str
    name: str = ""
    kind: int = rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD
    attributes: dict[str, str] = field(default_factory=dict)


class CallControl(Protocol):
    """A phone call's controls, run on the loop that owns the call's transport."""

    async def transfer(self, to: str) -> None:
        """Hand the caller to ``to`` (``+15551234567``, ``tel:+1...`` or ``sip:...``)."""

    async def hangup(self) -> None:
        """End the call for everyone."""

    async def send_dtmf(self, digits: str) -> None:
        """Play keypad digits to the caller."""

    async def sip_participant(self, call_to: str) -> str:
        """The job asked for a phone participant ``call_to`` (``add_sip_participant``):
        return the call's id once that person is on the call, or raise."""


@dataclass
class _Call:
    transport: Transport
    loop: asyncio.AbstractEventLoop  # the loop that owns the transport
    caller: Caller | None = None
    metadata: str = ""
    control: CallControl | None = None
    started: asyncio.Event = field(default_factory=asyncio.Event)
    ended: asyncio.Event = field(default_factory=asyncio.Event)
    job: JobContext | None = None
    job_loop: asyncio.AbstractEventLoop | None = None


_calls: dict[str, _Call] = {}

# RFC 4733 event codes, as LiveKit SIP reports them in ``SipDTMF.code``
DTMF_CODES = {
    **{str(i): i for i in range(10)},
    "*": 10,
    "#": 11,
    "A": 12,
    "B": 13,
    "C": 14,
    "D": 15,
}
_original_start: Any = None
_cloud_warned = False


def _input_filter(kwargs: dict[str, Any], room: Any) -> tuple[Any, int, int] | None:
    """The noise-cancellation frame processor ``AgentSession.start`` asked for, with the
    rate and frame size it runs at, or None.

    It comes from ``room_options.audio_input`` or the older ``room_input_options``; a
    selector is asked with the call's caller. LiveKit Cloud's own filters (Krisp and the
    like, given as ``NoiseCancellationOptions``) run inside a LiveKit room and can't run
    here: they are left out, with one warning.
    """
    global _cloud_warned
    from livekit.agents.types import NOT_GIVEN
    from livekit.agents.voice.room_io.types import NoiseCancellationParams, RoomOptions

    opts = RoomOptions._ensure_options(
        kwargs.get("room_options", NOT_GIVEN),
        room_input_options=kwargs.get("room_input_options", NOT_GIVEN),
    )
    audio = opts.get_audio_input_options()
    nc = audio.noise_cancellation if audio is not None else None
    if nc is not None and not isinstance(nc, rtc.FrameProcessor) and callable(nc):
        person = next(iter(room.remote_participants.values()), None)
        nc = nc(NoiseCancellationParams(person, None)) if person else None  # type: ignore[arg-type]
    if isinstance(nc, rtc.NoiseCancellationOptions):
        if not _cloud_warned:
            _cloud_warned = True
            logger.warning(
                "noise_cancellation %s runs on LiveKit Cloud and can't run on Any SFU: "
                "the caller's audio goes to the session unfiltered. A frame-processor "
                "filter runs here.",
                nc.module_id,
            )
        return None
    if not isinstance(nc, rtc.FrameProcessor) or audio is None:
        return None
    return nc, audio.sample_rate, audio.frame_size_ms


def install_session_hook() -> None:
    """Wrap ``AgentSession.start`` once so jobs run by a ``CallRunner`` use their call."""
    global _original_start
    if _original_start is not None:
        return
    _original_start = original = AgentSession.start

    @functools.wraps(original)
    async def start(self: AgentSession, *args: Any, **kwargs: Any) -> Any:
        ctx = get_job_context(required=False)
        call = (
            _calls.get(ctx.job.room.name)
            if ctx is not None and ctx.is_fake_job()
            else None
        )
        if call is None:
            return await original(self, *args, **kwargs)
        found = _input_filter(kwargs, ctx.room if ctx is not None else None)
        options = RoomOptions._ensure_options(
            kwargs.get("room_options", NOT_GIVEN),
            room_input_options=kwargs.get("room_input_options", NOT_GIVEN),
            room_output_options=kwargs.get("room_output_options", NOT_GIVEN),
        )
        for key in _ROOM_KWARGS:
            kwargs.pop(key, None)
        kwargs.setdefault("record", False)
        _bind(call, ctx, self, found, options)
        return await original(self, *args, **kwargs)

    AgentSession.start = start  # type: ignore[method-assign]


def _own_room(name: str, caller: Caller | None) -> Any:
    """A stand-in room for one job.

    LiveKit gives every fake job the same cached mock room, so calls running side by side
    would share one remote participant and one (mocked) event emitter. Each call gets a
    fresh mock instead, with a working emitter (``on``, ``once``, ``off``, ``emit``) and,
    when there is one, the caller as its remote participant.
    """
    room = create_mock_room.__wrapped__()
    emitter: rtc.EventEmitter[str] = rtc.EventEmitter()
    room.on, room.once, room.off, room.emit = (
        emitter.on,
        emitter.once,
        emitter.off,
        emitter.emit,
    )
    room.name = name
    if caller is not None:
        for p in room.remote_participants.values():
            p.identity = caller.identity
            p.name = caller.name
            p.kind = caller.kind
            p.attributes = dict(caller.attributes)
            p.metadata = ""
    return room


def wrap_entrypoint(server: AgentServer) -> None:
    """Wrap ``server``'s entrypoint once so a call's caller is in the room before it runs."""
    entry = server._entrypoint_fnc
    if entry is None or getattr(entry, "_shipvoice_wrapped", False):
        return

    @functools.wraps(entry)
    async def entrypoint(ctx: JobContext) -> None:
        call = _calls.get(ctx.job.room.name) if ctx.is_fake_job() else None
        if call is not None:
            ctx._room = _own_room(ctx.job.room.name, call.caller)
            if call.metadata:
                ctx.job.metadata = call.metadata
            if call.control is not None:
                _PhoneControls(ctx, call).install()
        if call is not None and call.caller is not None:
            logger.info(
                "job %s: caller %s, attributes %s",
                ctx.job.room.name,
                call.caller.identity,
                sorted(call.caller.attributes),
            )
        await entry(ctx)

    entrypoint._shipvoice_wrapped = True  # type: ignore[attr-defined]
    server._entrypoint_fnc = entrypoint


class _PhoneControls:
    """A job's phone controls, acting on its call's ``CallControl`` (see the module doc).

    They run on the job's loop and hand each request to the call's loop.
    """

    def __init__(self, ctx: JobContext, call: _Call) -> None:
        self.ctx, self.call = ctx, call
        assert call.control is not None
        self.control: CallControl = call.control

    def install(self) -> None:
        ctx = self.ctx
        ctx.transfer_sip_participant = self.transfer_sip_participant  # type: ignore[method-assign]
        ctx.add_sip_participant = self.add_sip_participant  # type: ignore[method-assign]
        ctx.delete_room = self.delete_room  # type: ignore[method-assign]
        ctx.__dict__["api"] = _PhoneAPI(self)  # ``JobContext.api`` is a cached property
        ctx.room.local_participant.publish_dtmf = self.publish_dtmf

    async def _run(self, fn: Any, *args: Any) -> Any:
        """Run ``fn(*args)`` on the call's loop; a refusal comes back as LiveKit's error."""
        fut = asyncio.run_coroutine_threadsafe(fn(*args), self.call.loop)
        try:
            return await asyncio.wrap_future(fut)
        except (ValueError, PermissionError, RuntimeError) as e:
            raise api.TwirpError("failed_precondition", str(e), status=412) from e

    # -- what the job calls ----------------------------------------------------------

    async def transfer(self, identity: str, to: str) -> None:
        logger.info("job %s: transfer %s to %s", self.ctx.job.room.name, identity, to)
        await self._run(self.control.transfer, to)

    async def dial(self, call_to: str, identity: str, name: str, wait: bool) -> Any:
        call_id = await self._run(self.control.sip_participant, call_to)
        p = next(iter(self.ctx.room.remote_participants.values()), None)
        if p is not None and identity:
            p.identity = identity
            if name:
                p.name = name
        return api.SIPParticipantInfo(
            participant_id=getattr(p, "sid", "") or "",
            participant_identity=identity or getattr(p, "identity", ""),
            room_name=self.ctx.job.room.name,
            sip_call_id=call_id,
        )

    async def hangup(self) -> None:
        logger.info("job %s: hang up", self.ctx.job.room.name)
        await self._run(self.control.hangup)

    def transfer_sip_participant(
        self, participant: Any, transfer_to: str, play_dialtone: bool = False
    ) -> asyncio.Future[Any]:
        identity = participant if isinstance(participant, str) else participant.identity
        return asyncio.ensure_future(self._transfer_info(identity, transfer_to))

    async def _transfer_info(self, identity: str, to: str) -> Any:
        await self.transfer(identity, to)
        return api.SIPParticipantInfo()

    def add_sip_participant(
        self,
        *,
        call_to: str,
        trunk_id: str = "",
        participant_identity: str = "",
        participant_name: Any = "",
    ) -> asyncio.Future[Any]:
        name = participant_name if isinstance(participant_name, str) else ""
        return asyncio.ensure_future(
            self.dial(call_to, participant_identity, name, True)
        )

    def delete_room(self, room_name: str | None = None) -> asyncio.Future[Any]:
        return asyncio.ensure_future(self._delete())

    async def _delete(self) -> Any:
        await self.hangup()
        return api.DeleteRoomResponse()

    async def publish_dtmf(self, *, code: int = 0, digit: str = "") -> None:
        await self._run(self.control.send_dtmf, digit)


class _PhoneAPI:
    """``ctx.api`` for a phone call: the ``sip`` and ``room`` calls a phone agent makes."""

    def __init__(self, controls: _PhoneControls) -> None:
        self.sip = _PhoneSIP(controls)
        self.room = _PhoneRoom(controls)

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(
            f"ctx.api.{name} is not available on this transport; ctx.api.sip "
            "(create_sip_participant, transfer_sip_participant) and ctx.api.room "
            "(delete_room, remove_participant) are"
        )

    async def aclose(self) -> None:
        pass

    async def __aenter__(self) -> _PhoneAPI:
        return self

    async def __aexit__(self, *_: Any) -> None:
        pass


class _PhoneSIP:
    def __init__(self, controls: _PhoneControls) -> None:
        self._c = controls

    async def create_sip_participant(self, create: Any, **_: Any) -> Any:
        return await self._c.dial(
            create.sip_call_to,
            create.participant_identity,
            create.participant_name,
            create.wait_until_answered,
        )

    async def transfer_sip_participant(self, transfer: Any, **_: Any) -> Any:
        await self._c.transfer(transfer.participant_identity, transfer.transfer_to)
        return api.SIPParticipantInfo()


class _PhoneRoom:
    def __init__(self, controls: _PhoneControls) -> None:
        self._c = controls

    async def delete_room(self, delete: Any = None, **_: Any) -> Any:
        await self._c.hangup()
        return api.DeleteRoomResponse()

    async def remove_participant(self, remove: Any = None, **_: Any) -> Any:
        await self._c.hangup()
        return api.RemoveParticipantResponse()


def _bind(
    call: _Call,
    ctx: JobContext,
    session: AgentSession,
    found: tuple[Any, int, int] | None = None,
    options: RoomOptions | None = None,
) -> None:
    """On the job's loop: give the session the call's media and tie their lifetimes."""
    t = call.transport
    call.job = ctx
    call.job_loop = asyncio.get_running_loop()
    if found is not None:
        processor, rate, frame_ms = found
        t.audio_input.use_filter(
            processor,
            sample_rate=rate,
            frame_ms=frame_ms,
            room=ctx.job.room.name,
            caller=call.caller.identity if call.caller is not None else "caller",
        )
    attach(session, t, options)
    t.audio_input.start()
    t.audio_output.start()

    async def _on_job_shutdown(*_: Any) -> None:
        # stop the agent audio on this loop, then let the transport's loop finish the call
        with contextlib.suppress(Exception):
            await t.audio_output.aclose()
        call.loop.call_soon_threadsafe(call.ended.set)

    ctx.add_shutdown_callback(_on_job_shutdown)
    session.on("close", lambda _ev: ctx.shutdown("agent session closed"))
    call.loop.call_soon_threadsafe(call.started.set)


class CallRunner:
    """Runs ``server``'s entrypoint for each call handed to ``run_call``."""

    def __init__(self, server: AgentServer, capacity: Capacity | None = None) -> None:
        self.server = server
        self.capacity = capacity or Capacity.from_env(server)
        self._task: asyncio.Task[None] | None = None
        self._calls: set[asyncio.Task[None]] = set()
        self._reporter: CallReporter | None = None

    async def start(self) -> None:
        """Start ``server`` without a LiveKit server. Returns once it accepts jobs."""
        install_session_hook()
        wrap_entrypoint(self.server)
        # one event loop per job, in this process: the job reaches the call's sockets
        self.server._job_executor_type = JobExecutorType.THREAD
        # devmode keeps no warm job; keep one so a call doesn't wait for setup_fnc (VAD load)
        # (one per seat with autoscale.enable, as on a LiveKit server)
        if isinstance(self.server._num_idle_processes, ServerEnvOption):
            seats = enabled(self.server)
            self.server._num_idle_processes = seats.seats if seats else 1
        ready = asyncio.Event()
        self.server.once("worker_started", lambda *_: ready.set())
        self._task = asyncio.create_task(
            self.server.run(devmode=True, unregistered=True)
        )
        done, _ = await asyncio.wait(
            [asyncio.create_task(ready.wait()), self._task],
            return_when=asyncio.FIRST_COMPLETED,
        )
        if self._task in done:
            self._task.result()  # raises the server's startup error
            raise RuntimeError("agent server stopped while starting")

    def report(self) -> None:
        """Start the reports to the autoscaler, if ``autoscale.enable`` was given a backend.
        Call it once calls can reach this worker: until then the backend counts it as
        booting."""
        seats = enabled(self.server)
        if seats is None or self._reporter is not None:
            return
        self._reporter = seats.reporter(self.capacity)
        if self._reporter is not None:
            self._reporter.start()

    async def run_call(
        self,
        name: str,
        transport: Transport,
        *,
        caller: Caller | None = None,
        metadata: str = "",
        control: CallControl | None = None,
    ) -> None:
        """Run the entrypoint for one call and return when the call is over.

        ``name`` must be unique among live calls; it becomes the job's room name. ``caller``
        sets who the job's remote participant is, ``metadata`` the job's metadata, and
        ``control`` what the job's phone controls act on.
        """
        self.capacity.call_started()
        try:
            await self._run(name, transport, caller, metadata, control)
        finally:
            self.capacity.call_ended()

    async def _run(
        self,
        name: str,
        transport: Transport,
        caller: Caller | None,
        metadata: str,
        control: CallControl | None,
    ) -> None:
        call = _Call(transport, asyncio.get_running_loop(), caller, metadata, control)
        _calls[name] = call
        try:
            await self.server.simulate_job(
                name, fake_job=True, agent_identity=f"agent-{name}"
            )
            ended = asyncio.create_task(call.ended.wait())
            closed = asyncio.create_task(transport.closed.wait())
            await asyncio.wait([ended, closed], return_when=asyncio.FIRST_COMPLETED)
            closed.cancel()
            if (
                not call.ended.is_set()
                and call.job is not None
                and call.job_loop is not None
            ):
                # the caller left: end the job the way LiveKit ends one, then wait for it
                with contextlib.suppress(RuntimeError):
                    call.job_loop.call_soon_threadsafe(call.job.shutdown, "call ended")
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(asyncio.shield(ended), 10)
            ended.cancel()
        finally:
            _calls.pop(name, None)
            await transport.aclose()

    def send_dtmf(self, name: str, digit: str) -> bool:
        """Hand a keypad digit the caller pressed to call ``name``'s job.

        The job's room emits ``sip_dtmf_received`` with an ``rtc.SipDTMF``, as it does for a
        LiveKit SIP caller, so ``ctx.room.on("sip_dtmf_received", ...)`` works unchanged.
        Returns False when the call or its job isn't running.
        """
        call = _calls.get(name)
        code = DTMF_CODES.get(digit)
        if call is None or call.job is None or call.job_loop is None or code is None:
            return False
        job = call.job

        def emit() -> None:
            caller = next(iter(job.room.remote_participants.values()), None)
            job.room.emit(
                "sip_dtmf_received",
                rtc.SipDTMF(code=code, digit=digit, participant=caller),
            )

        try:
            call.job_loop.call_soon_threadsafe(emit)
        except RuntimeError:  # the job's loop is closed
            return False
        return True

    def spawn_call(
        self,
        name: str,
        transport: Transport,
        *,
        caller: Caller | None = None,
        metadata: str = "",
        control: CallControl | None = None,
    ) -> asyncio.Task[None]:
        """``run_call`` as a task the runner keeps track of. The call counts from now, so a
        place released just before this is never seen free."""
        self.capacity.call_started()
        task = asyncio.create_task(
            self._run(name, transport, caller, metadata, control)
        )
        self._calls.add(task)
        task.add_done_callback(self._calls.discard)
        task.add_done_callback(lambda _: self.capacity.call_ended())
        return task

    async def aclose(self) -> None:
        if self._reporter is not None:
            await self._reporter.close()
        for task in list(self._calls):
            task.cancel()
        if self._calls:
            await asyncio.wait(self._calls, timeout=10)
        try:
            # LiveKit waits for every job process to finish; never let one stuck job hang us
            await asyncio.wait_for(self.server.aclose(), CLOSE_TIMEOUT_S)
        except TimeoutError:
            logger.warning(
                "AgentServer did not close in %.0f s; stopping anyway", CLOSE_TIMEOUT_S
            )
        except Exception:
            logger.debug("AgentServer close failed", exc_info=True)
        if self._task is not None:
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(self._task, 10)
