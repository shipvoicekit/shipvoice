"""The router's own lifespan inside a user's app: order, nesting, no lifespan, mount, unreachable."""

import asyncio
import contextlib
import time

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from shipvoice.sipline import _line as lines
from tests.sipline.fake_registrar import FakeRegistrar

PW = "s3cret-pw"


@pytest.fixture
def fake():
    """A fake registrar on its own loop in a thread, since TestClient runs the app on another."""
    import threading

    box, loop = {}, asyncio.new_event_loop()

    def run():
        asyncio.set_event_loop(loop)
        box["reg"] = loop.run_until_complete(
            FakeRegistrar(users={"line-test": PW}).start()
        )
        loop.run_forever()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    while "reg" not in box:
        time.sleep(0.01)
    yield box["reg"]
    loop.call_soon_threadsafe(loop.stop)


def cfg(fake, **kw):
    return lines.LineConfig(
        registrar=f"127.0.0.1:{fake.addr[1]}",
        user="line-test",
        password=PW,
        local_host="127.0.0.1",
        contact="sip:line-test@lk.example:5060",
        **kw,
    )


def wait_registered(c, path="/lines"):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        r = c.get(path)
        if (
            r.status_code == 200
            and r.json()["lines"]
            and r.json()["lines"][0]["state"] == "registered"
        ):
            return r.json()["lines"][0]
        time.sleep(0.05)
    raise AssertionError(c.get(path).text)


def test_with_the_apps_own_lifespan_order(fake):
    events = []

    @contextlib.asynccontextmanager
    async def theirs(app):
        events.append("their start")
        app.state.db = "ready"  # their own state stays theirs
        yield
        events.append("their stop")

    app = FastAPI(lifespan=theirs)
    app.include_router(lines.router(cfg(fake)), prefix="/lines")
    with TestClient(app) as c:
        line = wait_registered(c)
        events.append("running")
        assert app.state.db == "ready"
        assert fake.contacts("line-test") == ["sip:line-test@lk.example:5060"]
        assert line["last_ok"] and line["last_error"] is None
    assert events == ["their start", "running", "their stop"]
    assert fake.contacts("line-test") == []  # signed out on shutdown


def test_ours_starts_after_theirs_and_stops_before(fake):
    seen = []

    @contextlib.asynccontextmanager
    async def theirs(app):
        seen.append(("their start", len(fake.seen)))
        yield
        seen.append(("their stop", fake.contacts("line-test")))

    app = FastAPI(lifespan=theirs)
    app.include_router(lines.router(cfg(fake)), prefix="/lines")
    with TestClient(app) as c:
        wait_registered(c)
    assert seen[0] == ("their start", 0)  # nothing sent before their startup ran
    assert seen[1] == (
        "their stop",
        [],
    )  # we had already signed out when theirs stopped


def test_without_an_app_lifespan(fake):
    app = FastAPI()
    app.include_router(lines.router(cfg(fake)), prefix="/lines")
    with TestClient(app) as c:
        wait_registered(c)


def test_nested_router(fake):
    app, api = FastAPI(), APIRouter()
    api.include_router(lines.router(cfg(fake)), prefix="/lines")
    app.include_router(api, prefix="/api")
    with TestClient(app) as c:
        wait_registered(c, "/api/lines")


def test_with_on_event_handlers(fake):
    import warnings

    warnings.simplefilter("ignore", DeprecationWarning)
    calls = []
    app = FastAPI()

    @app.on_event("startup")
    async def s():
        calls.append("startup")

    @app.on_event("shutdown")
    async def d():
        calls.append("shutdown")

    app.include_router(lines.router(cfg(fake)), prefix="/lines")
    with TestClient(app) as c:
        wait_registered(c)
    assert calls == ["startup", "shutdown"]


def test_mounted_sub_app_gives_a_clear_error(fake):
    app, sub = FastAPI(), FastAPI()
    sub.include_router(lines.router(cfg(fake)), prefix="/lines")
    app.mount("/sub", sub)
    with TestClient(app) as c:
        r = c.get("/sub/lines")
        assert r.status_code == 503 and "app.mount()" in r.json()["detail"]
    assert fake.seen == []


def test_without_testclient_context_the_task_never_starts(fake):
    app = FastAPI()
    app.include_router(lines.router(cfg(fake)), prefix="/lines")
    r = TestClient(app).get("/lines")  # no "with": lifespan never ran
    assert r.status_code == 503 and "lifespan did not run" in r.json()["detail"]


def test_unreachable_provider_does_not_hold_up_startup():
    c_ = lines.LineConfig(registrar="registrar.invalid", user="line-test", password=PW)
    app = FastAPI()
    app.include_router(lines.router(c_), prefix="/lines")
    t = time.monotonic()
    with TestClient(app) as c:
        assert time.monotonic() - t < 1.0
        assert c.get("/health-free").status_code == 404  # the app serves at once
        end = time.monotonic() + 5
        while (
            c.get("/lines").json()["lines"][0]["state"] != "retrying"
            and time.monotonic() < end
        ):
            time.sleep(0.05)
        line = c.get("/lines").json()["lines"][0]
        assert line["state"] == "retrying" and "resolve" in line["last_error"]
    # and it stops promptly too
    assert time.monotonic() - t < 6


def test_silent_provider_does_not_hold_up_startup_or_shutdown(fake):
    fake.drop = 10_000
    app = FastAPI()
    app.include_router(lines.router(cfg(fake)), prefix="/lines")
    t = time.monotonic()
    with TestClient(app) as c:
        assert time.monotonic() - t < 1.0
        assert c.get("/lines").json()["lines"][0]["state"] in (
            "checking",
            "registering",
            "retrying",
        )
    assert time.monotonic() - t < 3


def test_no_config_is_not_an_error():
    app = FastAPI()
    app.include_router(
        lines.router(lines.LineConfig(registrar="", user="", password="")),
        prefix="/lines",
    )
    with TestClient(app) as c:
        assert c.get("/lines").json() == {"lines": []}


def test_status_never_shows_the_login_or_addresses(fake):
    app = FastAPI()
    app.include_router(lines.router(cfg(fake)), prefix="/lines")
    with TestClient(app) as c:
        wait_registered(c)
        text = c.get("/lines").text
        for private in (PW, "response=", "line-test", "127.0.0.1", "lk.example"):
            assert private not in text
