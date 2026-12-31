"""The LiveKit dialer hangs up a callback it could not finish, so nobody sits in silence."""

from __future__ import annotations

import asyncio
from typing import Any, ClassVar

import pytest
from livekit import api

from shipvoice.queue import Booked, livekit_dialer
from shipvoice.queue._store import Call


class FakeLiveKit:
    """Stands in for api.LiveKitAPI: notes what is asked, and fails where told."""

    deleted: ClassVar[list[str]] = []
    dispatch_fails = False
    answer_hangs = False

    def __init__(self, *args: Any) -> None:
        outer = self

        class Sip:
            async def create_sip_participant(self, request: Any) -> None:
                if outer.answer_hangs:
                    await asyncio.sleep(60)

        class Dispatch:
            async def create_dispatch(self, request: Any) -> None:
                if outer.dispatch_fails:
                    raise RuntimeError("no agent")

        class Room:
            async def delete_room(self, request: Any) -> None:
                FakeLiveKit.deleted.append(request.room)

        self.sip, self.agent_dispatch, self.room = Sip(), Dispatch(), Room()

    async def __aenter__(self) -> FakeLiveKit:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


@pytest.fixture
def lk(monkeypatch):
    FakeLiveKit.deleted = []
    FakeLiveKit.dispatch_fails = FakeLiveKit.answer_hangs = False
    monkeypatch.setattr(api, "LiveKitAPI", FakeLiveKit)
    return FakeLiveKit


BOOKED = Booked(7, Call("c7", number="+14165550112"), "dialing", 0.0, 1)


async def test_answered_and_the_agent_sent_in(lk):
    assert await livekit_dialer("ST_x", "front-desk")(BOOKED) == "queue-callback-7"
    assert lk.deleted == []


async def test_answered_but_no_agent_could_be_sent_hangs_up(lk):
    lk.dispatch_fails = True
    with pytest.raises(RuntimeError):
        await livekit_dialer("ST_x", "front-desk")(BOOKED)
    assert lk.deleted == ["queue-callback-7"]


async def test_stopped_while_it_rings_hangs_up(lk):
    lk.answer_hangs = True
    ringing = asyncio.create_task(livekit_dialer("ST_x", "front-desk")(BOOKED))
    await asyncio.sleep(0.05)
    ringing.cancel()
    with pytest.raises(asyncio.CancelledError):
        await ringing
    assert lk.deleted == ["queue-callback-7"]
