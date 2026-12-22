"""A fake vendor API on localhost for any plugin test that asks for `service`."""

from collections.abc import Iterator

import pytest

from tests.plugins.service import Service, start


@pytest.fixture
def service() -> Iterator[Service]:
    fake = Service()
    server = start(fake)
    yield fake
    server.shutdown()
    server.server_close()
