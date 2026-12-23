"""shipvoice.transports._core.runner relies on LiveKit Agents internals that its public API doesn't
promise. CI runs this file on livekit-agents 1.9.2 (the floor) and the newest 1.9.x. If one
of these fails after a livekit-agents release, fix runner.py before widening the range in
pyproject.toml."""

import inspect
from importlib.metadata import version

from livekit.agents import AgentServer, AgentSession, JobContext, get_job_context
from livekit.agents.ipc import job_proc_lazy_main
from livekit.agents.worker import JobExecutorType
from packaging.version import Version

from shipvoice.transports._core import runner


def test_supported_version():
    assert Version("1.9.2") <= Version(version("livekit-agents")) < Version("1.10")


def test_server_runs_without_livekit_and_simulates_jobs():
    run = inspect.signature(AgentServer.run).parameters
    assert {"devmode", "unregistered"} <= run.keys()
    sim = inspect.signature(AgentServer.simulate_job).parameters
    assert {"room", "fake_job", "agent_identity"} <= sim.keys()
    # the job's room name is the call id; a fake job gets a mock room instead of a real one
    src = inspect.getsource(AgentServer.simulate_job)
    assert "models.Room(sid=" in src and "name=room" in src
    assert "create_mock_room" in inspect.getsource(job_proc_lazy_main)


def test_each_call_can_have_its_own_mock_room():
    # the cached mock room is shared by every fake job; runner builds uncached ones and
    # swaps them in as the job context's room
    from livekit.agents.ipc.mock_room import create_mock_room

    assert create_mock_room.__wrapped__() is not create_mock_room.__wrapped__()
    assert "self._room = room" in inspect.getsource(JobContext.__init__)
    assert "return self._room" in inspect.getsource(JobContext.room.fget)


def test_thread_executor_is_settable():
    assert JobExecutorType.THREAD
    assert "_job_executor_type" in inspect.getsource(AgentServer.__init__)
    assert "self._job_executor_type" in inspect.getsource(AgentServer.run)
    assert "self._num_idle_processes" in inspect.getsource(AgentServer.run)


def test_job_context_api():
    assert callable(JobContext.is_fake_job)
    assert callable(JobContext.add_shutdown_callback)
    assert callable(JobContext.shutdown)
    assert "required" in inspect.signature(get_job_context).parameters


def test_session_start_keeps_preset_audio_without_a_room():
    runner.install_session_hook()
    original = runner._original_start
    params = inspect.signature(original).parameters
    assert {"agent", "room", "room_options", "record"} <= params.keys()
    assert set(runner._ROOM_KWARGS) <= params.keys()
    # with no room, start() must use session.input.audio / output.audio as set
    src = inspect.getsource(original)
    assert "elif is_given(room)" in src


def test_hook_is_installed_once():
    runner.install_session_hook()
    first = AgentSession.start
    runner.install_session_hook()
    assert AgentSession.start is first
    assert first.__wrapped__ is runner._original_start


def test_entrypoint_and_mock_room_for_callers():
    # runner.wrap_entrypoint swaps the registered entrypoint before the server runs
    assert "self._entrypoint_fnc = f" in inspect.getsource(AgentServer.rtc_session)
    assert "job_entrypoint_fnc=self._entrypoint_fnc" in inspect.getsource(
        AgentServer.run
    )
    # the fake room has one active remote participant whose fields we can set
    from livekit import rtc
    from livekit.agents.ipc.mock_room import create_mock_room

    room = create_mock_room()
    (p,) = room.remote_participants.values()
    assert p.state == rtc.ParticipantState.PARTICIPANT_STATE_ACTIVE
    p.kind = rtc.ParticipantKind.PARTICIPANT_KIND_SIP
    p.attributes = {"sip.phoneNumber": "+1"}
    assert p.attributes["sip.phoneNumber"] == "+1"


def test_job_phone_controls_can_be_replaced_per_job():
    # runner._PhoneControls sets these on the job's context; in a fake job they do nothing
    import functools

    from livekit.agents import JobContext

    assert isinstance(
        inspect.getattr_static(JobContext, "api"), functools.cached_property
    )
    for name, arg in (
        ("transfer_sip_participant", "transfer_to"),
        ("add_sip_participant", "call_to"),
        ("delete_room", "room_name"),
    ):
        fn = getattr(JobContext, name)
        assert arg in inspect.signature(fn).parameters
        assert "is_fake_job()" in inspect.getsource(fn)
    # EndCallTool hangs up through the job's delete_room
    from livekit.agents.beta.tools import end_call

    assert "job_ctx.delete_room()" in inspect.getsource(end_call)
