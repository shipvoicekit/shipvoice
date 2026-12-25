"""What the dispatcher (``shipvoice.anysfu.dispatch``) has to know about Cloudflare calls:
which requests start one or belong to one, and how to place, end and clean one up."""

from __future__ import annotations

import contextlib
import hmac
import json
from typing import Any

from aiohttp import web

from shipvoice.anysfu._core.capacity import Full

from . import phone as _phone
from .api import CloudflareError
from .phone import DialConfig, DialRefused, PhoneConfig

_BY_BODY = ("/api/answer", "/api/hangup", "/api/video")
_BY_QUERY = ("/api/stats", "/api/events")


def make_dispatcher(
    url: str, st: Any, phone: PhoneConfig | None, dial: DialConfig | None
) -> Any:
    """The dispatcher for one server's state (``server._State``)."""
    from shipvoice.anysfu.dispatch._worker import Dispatcher, New, Part

    async def classify(request: web.Request) -> New | Part | None:
        path = request.path
        if path == "/api/call":
            return New("browser")
        if path in _BY_QUERY:
            return Part(request.query.get("callId", ""))
        if path in _BY_BODY:
            body = _json(await request.read())
            return Part(str(body.get("callId") or ""))
        if phone is None or not path.startswith("/sip/"):
            return None
        if path == _phone.WEBHOOK_PATH:
            raw = await request.read()
            if not _phone.verify_signature(request.headers, raw, phone.signing_secret):
                return None  # refused here, not passed on
            event = _json(raw)
            destination = str(event.get("destination") or "")
            call_id = str(event.get("callId") or "")
            if event.get("type") != "sip.incoming_call":
                return Part(call_id)
            if destination.startswith(_phone.OUT_PREFIX):  # Twilio, for a dial of ours
                return Part(destination[len(_phone.OUT_PREFIX) :])
            return New("phone", key=call_id, alone=True)
        token = path.rsplit("/", 1)[-1].encode()
        if not phone.twiml_token or not hmac.compare_digest(
            token, phone.twiml_token.encode()
        ):
            return None
        if path.startswith(_phone.DIAL_PATH + "/"):
            return New("dial")
        dial_id = request.query.get("dial", "")
        return Part(dial_id) if dial_id else None

    async def place(number: str, metadata: Any) -> dict[str, Any]:
        try:
            return {"call": (await st.phone.dial(number, metadata)).id}
        except Full as e:
            return {"full": e.reason}
        except DialRefused as e:
            return {"error": str(e)}
        except Exception as e:
            return {"error": f"could not place the call: {e}"}

    async def end(key: str) -> bool:
        if key in st.calls:
            await st.calls[key][1].aclose()
        elif st.phone is not None and key in st.phone.dials:
            await st.phone.hangup_dial(st.phone.dials[key])
        elif st.phone is not None and key in st.phone.calls:
            await st.phone.calls[key].aclose()  # the job ends, and hangs up
        else:
            return False
        return True

    async def reap(key: str, info: dict[str, Any]) -> None:
        """End a call whose worker crashed, so nobody stays on a silent line. A browser's
        call needs nothing: its page loses the socket and the SFU drops the session."""
        legs = [key] if info["direction"] == "in" else info.get("aliases", ())
        if info["direction"] == "browser":
            return
        for call_id in legs:
            with contextlib.suppress(CloudflareError):  # over already
                await st.sfu.sip_terminate(call_id, "agent_error")
        sid = info.get("sid")
        if sid and st.phone is not None and st.phone.twilio is not None:
            for status in ("canceled", "completed"):  # ringing, or up
                with contextlib.suppress(Exception):
                    await st.phone.twilio.update_call(sid, status=status)

    return Dispatcher(
        url,
        agent_name=st.runner.server._agent_name,
        capacity=st.runner.capacity,
        classify=classify,
        end=end,
        reap=reap,
        dial=place if dial is not None else None,
    )


def _json(raw: bytes) -> dict[str, Any]:
    try:
        body = json.loads(raw)
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
