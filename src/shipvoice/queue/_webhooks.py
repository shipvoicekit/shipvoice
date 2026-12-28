"""What the queue tells your own systems, as signed POSTs.

Set SHIPVOICE_QUEUE_WEBHOOK_URL and SHIPVOICE_QUEUE_WEBHOOK_SECRET. Each POST
carries X-Shipvoice-Signature, the hex HMAC-SHA256 of the body with the secret.
A POST that fails is tried three more times, and none of it holds up the call.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
from datetime import UTC, datetime

import aiohttp

URL_ENV = "SHIPVOICE_QUEUE_WEBHOOK_URL"
SECRET_ENV = "SHIPVOICE_QUEUE_WEBHOOK_SECRET"
HEADER = "X-Shipvoice-Signature"
_WAITS_S = (1.0, 2.0, 4.0)

log = logging.getLogger("shipvoice.queue")


def signature(body: bytes, secret: str) -> str:
    """What X-Shipvoice-Signature holds for this body."""
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class Webhooks:
    """One call's events on their way out."""

    def __init__(self) -> None:
        self._url = os.environ.get(URL_ENV, "")
        self._secret = os.environ.get(SECRET_ENV, "")
        self._sending: set[asyncio.Task[None]] = set()
        if self._url and not self._secret:
            log.error("queue: no webhooks go out until %s is set", SECRET_ENV)

    def emit(self, event: str, **fields: object) -> None:
        if not (self._url and self._secret):
            return
        # The id is the same on every try, so a receiver can drop repeats.
        payload = {
            "event": event,
            "id": f"evt_{secrets.token_hex(12)}",
            **fields,
            "at": datetime.now(UTC).isoformat(timespec="milliseconds"),
        }
        body = json.dumps(payload, separators=(",", ":")).encode()
        task = asyncio.create_task(self._send(event, body))
        self._sending.add(task)
        task.add_done_callback(self._sending.discard)

    async def _send(self, event: str, body: bytes) -> None:
        headers = {
            "Content-Type": "application/json",
            HEADER: signature(body, self._secret),
        }
        timeout = aiohttp.ClientTimeout(total=5)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            for wait in (*_WAITS_S, None):
                try:
                    async with http.post(self._url, data=body, headers=headers) as r:
                        if r.status < 300:
                            return
                        problem = f"HTTP {r.status}"
                except (aiohttp.ClientError, TimeoutError) as error:
                    problem = type(error).__name__
                if wait is not None:
                    await asyncio.sleep(wait)
        log.error("queue: webhook %s was not delivered: %s", event, problem)

    async def flush(self, timeout: float = 5.0) -> None:
        """Give what is still on its way a moment before the process ends."""
        if self._sending:
            await asyncio.wait(set(self._sending), timeout=timeout)
