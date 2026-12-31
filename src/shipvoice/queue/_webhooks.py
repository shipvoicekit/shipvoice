"""What the queue tells your own systems, as signed POSTs from the backend.

Set SHIPVOICE_QUEUE_WEBHOOK_URL and SHIPVOICE_QUEUE_WEBHOOK_SECRET where the queue's
router runs. Each POST carries X-Shipvoice-Signature, the hex HMAC-SHA256 of the body
with the secret. Events wait in the store's outbox, so each goes out once however many
workers run, and one that fails is tried three more times. None of it holds up a call.

    call.waiting  call.seated  call.left  call.closed  queue.full  queue.rules_changed
    call.callback_booked  call.callback_changed  call.callback_dialed  call.callback_missed
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from datetime import UTC, datetime

import aiohttp

from ._store import Event, Store

URL_ENV = "SHIPVOICE_QUEUE_WEBHOOK_URL"
SECRET_ENV = "SHIPVOICE_QUEUE_WEBHOOK_SECRET"
HEADER = "X-Shipvoice-Signature"

log = logging.getLogger("shipvoice.queue")


def signature(body: bytes, secret: str) -> str:
    """What X-Shipvoice-Signature holds for this body."""
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def body_of(event: Event) -> bytes:
    at = datetime.fromtimestamp(event.at, UTC).isoformat(timespec="milliseconds")
    payload = {"event": event.event, "id": event.id, **event.payload, "at": at}
    return json.dumps(payload, separators=(",", ":")).encode()


class Sender:
    """Sends what is in the outbox. Without a URL and secret it only empties it."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._url = os.environ.get(URL_ENV, "")
        self._secret = os.environ.get(SECRET_ENV, "")
        self._http: aiohttp.ClientSession | None = None
        if self._url and not self._secret:
            log.error("queue: no webhooks go out until %s is set", SECRET_ENV)

    async def send(self) -> None:
        for event in await self._store.outbox():
            if not (self._url and self._secret):
                await self._store.sent(event, True)
                continue
            body = body_of(event)
            headers = {
                "Content-Type": "application/json",
                HEADER: signature(body, self._secret),
            }
            ok, problem = False, ""
            try:
                if self._http is None:
                    self._http = aiohttp.ClientSession(
                        timeout=aiohttp.ClientTimeout(total=5)
                    )
                async with self._http.post(self._url, data=body, headers=headers) as r:
                    ok, problem = r.status < 300, f"HTTP {r.status}"
            except (aiohttp.ClientError, TimeoutError) as error:
                problem = type(error).__name__
            if not ok:
                log.warning(
                    "queue: webhook %s not delivered yet: %s", event.event, problem
                )
            await self._store.sent(event, ok)

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.close()
