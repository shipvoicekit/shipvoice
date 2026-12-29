"""The example Dockerfile's command, run as a container host runs it: SIGTERM to the container's first process must
reach uvicorn, so the line un-registers its own Contact."""

import asyncio
import json
import os
import re
import shutil
import signal
import sys

from tests.sipline.fake_registrar import FakeRegistrar
from tests.sipline.test_register import PW, until

EXAMPLE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "examples",
    "sipline",
)


def docker_cmd() -> list[str]:
    with open(os.path.join(EXAMPLE, "Dockerfile")) as f:
        text = f.read()
    cmd = json.loads(re.search(r"^CMD (\[.*\])$", text, re.MULTILINE).group(1))
    # Debian's sh (dash, in python:*-slim) keeps itself as PID 1 without exec; macOS sh happens to
    # exec a lone command anyway, so this line, not the run below, is what guards it everywhere.
    assert cmd[:2] == ["sh", "-c"] and cmd[2].startswith("exec uvicorn ")
    return cmd


async def test_sigterm_reaches_uvicorn_and_unregisters(tmp_path):
    shutil.copy(os.path.join(EXAMPLE, "main.py"), tmp_path)
    reg = await FakeRegistrar(users={"line-test": PW}).start()
    env = {
        **os.environ,
        "PORT": "18471",
        "SIPLINE_REGISTRAR": f"127.0.0.1:{reg.addr[1]}",
        "SIPLINE_USER": "line-test",
        "SIPLINE_PASSWORD": PW,
        "PATH": os.path.dirname(sys.executable)
        + os.pathsep
        + os.environ.get("PATH", ""),
    }
    p = await asyncio.create_subprocess_exec(
        *docker_cmd(),
        cwd=tmp_path,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        await until(lambda: len(reg.contacts("line-test")) == 1, timeout=15)
        p.send_signal(
            signal.SIGTERM
        )  # to the first process, as a container runtime does
        out, _ = await asyncio.wait_for(p.communicate(), 15)
    finally:
        if p.returncode is None:
            p.kill()
        reg.close()
    text = out.decode()
    assert "app lifespan stop" in text, text[-2000:]
    assert "unregistered" in text
    assert reg.contacts("line-test") == []
