"""Instantly's API v2, as the client's own workspace key reaches it.

Only what ShipVoice reads and changes: the sending mailboxes (Instantly calls
them accounts), their sending in a day, the campaigns with their counts, a new
campaign saved as a draft, pausing and starting one, adding leads, and the
emails the workspace sent and received, and answering one. Every
call carries a 10 second timeout, a reply 30. A 429 is retried after its Retry-After, at
most twice; anything else Instantly refuses is raised with its own words.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import date
from typing import Any

import httpx

from shipvoice.sdk.plugins import OutreachRefused, OutreachUnreachable

BASE = "https://api.instantly.ai/api/v2"
TIMEOUT_S = 10.0
# Instantly sends a reply while we wait.
REPLY_TIMEOUT_S = 30.0
# Retries after a 429, and the longest wait between them.
RETRIES = 2
MOST_WAIT_S = 5.0
# Pages of 100 read before stopping: a workspace with more is read in part.
MOST_PAGES = 10
# Instantly's daily mailbox stats take at most this many mailboxes a request.
DAILY_MOST_MAILBOXES = 200


def _said(answer: httpx.Response) -> str:
    try:
        body = answer.json()
    except ValueError:
        return ""
    if isinstance(body, dict):
        for key in ("message", "error"):
            if isinstance(body.get(key), str):
                return str(body[key])
    return ""


def _unsure(answer: httpx.Response) -> bool:
    """Instantly refused, but the email may have gone out all the same (its
    docs, reply to an email, read 2026-12-23)."""
    try:
        body = answer.json()
    except ValueError:
        return False
    return isinstance(body, dict) and body.get("send_outcome_unknown") is True


def _wait(answer: httpx.Response) -> float:
    try:
        return min(float(answer.headers.get("Retry-After") or 1), MOST_WAIT_S)
    except ValueError:
        return 1.0


class InstantlyApi:
    """One workspace's API, through the host's httpx client."""

    def __init__(self, client: httpx.AsyncClient, key: str) -> None:
        self._client = client
        self._key = key

    async def _call(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        timeout: float = TIMEOUT_S,
    ) -> Any:
        for attempt in range(RETRIES + 1):
            try:
                answer = await self._client.request(
                    method,
                    BASE + path,
                    headers={"Authorization": f"Bearer {self._key}"},
                    params=params,
                    json=body,
                    timeout=timeout,
                )
            except httpx.HTTPError as error:
                raise OutreachUnreachable(type(error).__name__) from error
            if answer.status_code == 429 and attempt < RETRIES:
                await asyncio.sleep(_wait(answer))
                continue
            break
        if answer.status_code >= 400:
            if _unsure(answer):
                raise OutreachUnreachable(_said(answer))
            raise OutreachRefused(answer.status_code, _said(answer))
        if not answer.content:
            return {}
        return answer.json()

    async def _pages(self, path: str, **params: Any) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        after: str | None = None
        for _ in range(MOST_PAGES):
            query = {"limit": 100, **params}
            if after:
                query["starting_after"] = after
            page = await self._call("GET", path, params=query)
            items.extend(page.get("items") or [])
            after = page.get("next_starting_after")
            if not after:
                break
        return items

    async def accounts(self) -> list[dict[str, Any]]:
        return await self._pages("/accounts")

    async def daily(
        self, start: date, end: date, emails: Sequence[str]
    ) -> list[dict[str, Any]]:
        """Each named mailbox's sending and replies per day, start and end
        included. Instantly requires the mailboxes named, at most 200 a
        request, and answers 413 without them (its docs, read 2026-12-15)."""
        rows: list[dict[str, Any]] = []
        named = list(dict.fromkeys(emails))
        for at in range(0, len(named), DAILY_MOST_MAILBOXES):
            found = await self._call(
                "GET",
                "/accounts/analytics/daily",
                params={
                    "start_date": start.isoformat(),
                    "end_date": end.isoformat(),
                    "emails": named[at : at + DAILY_MOST_MAILBOXES],
                },
            )
            if isinstance(found, list):
                rows.extend(found)
        return rows

    async def campaigns(self) -> list[dict[str, Any]]:
        return await self._pages("/campaigns")

    async def campaign(self, campaign_id: str) -> dict[str, Any]:
        found = await self._call("GET", f"/campaigns/{campaign_id}")
        return found if isinstance(found, dict) else {}

    async def campaign_counts(self) -> list[dict[str, Any]]:
        found = await self._call("GET", "/campaigns/analytics")
        return found if isinstance(found, list) else []

    async def create_campaign(self, body: dict[str, Any]) -> dict[str, Any]:
        found = await self._call("POST", "/campaigns", body=body)
        return found if isinstance(found, dict) else {}

    async def change_campaign(
        self, campaign_id: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        found = await self._call("PATCH", f"/campaigns/{campaign_id}", body=body)
        return found if isinstance(found, dict) else {}

    async def activate(self, campaign_id: str) -> None:
        await self._call("POST", f"/campaigns/{campaign_id}/activate")

    async def pause(self, campaign_id: str) -> None:
        await self._call("POST", f"/campaigns/{campaign_id}/pause")

    async def leads(
        self, campaign_id: str, email: str | None = None
    ) -> list[dict[str, Any]]:
        """A campaign's leads, each with its click count and last click; only
        the one with this email when it is named."""
        items: list[dict[str, Any]] = []
        after: str | None = None
        for _ in range(MOST_PAGES):
            body: dict[str, Any] = {"campaign": campaign_id, "limit": 100}
            if email:
                body["contacts"] = [email]
            if after:
                body["starting_after"] = after
            page = await self._call("POST", "/leads/list", body=body)
            items.extend(page.get("items") or [])
            after = page.get("next_starting_after")
            if not after:
                break
        return items

    async def remove_lead(self, lead_id: str) -> None:
        """Delete one lead by its id. One already gone is gone."""
        try:
            await self._call("DELETE", f"/leads/{lead_id}")
        except OutreachRefused as refused:
            if refused.status != 404:
                raise

    async def add_leads(
        self,
        campaign_id: str,
        leads: list[dict[str, Any]],
        *,
        skip_if_in_campaign: bool = True,
        skip_if_in_workspace: bool = False,
    ) -> dict[str, Any]:
        """Add leads to a campaign. skip_if_in_workspace also skips one in any
        list of the workspace, and wins over the other flag (Instantly's v2
        docs, checked 2026-12-19)."""
        body: dict[str, Any] = {
            "campaign_id": campaign_id,
            "leads": leads,
            "skip_if_in_campaign": skip_if_in_campaign,
        }
        if skip_if_in_workspace:
            body["skip_if_in_workspace"] = True
        found = await self._call("POST", "/leads/add", body=body)
        return found if isinstance(found, dict) else {}

    async def emails(self, since: str, after: str | None, most: int) -> dict[str, Any]:
        """One page of the workspace's emails created at or after since,
        oldest first."""
        params: dict[str, Any] = {
            "limit": max(1, min(most, 100)),
            "min_timestamp_created": since,
            "sort_order": "asc",
        }
        if after:
            params["starting_after"] = after
        found = await self._call("GET", "/emails", params=params)
        return found if isinstance(found, dict) else {}

    async def email(self, email_id: str) -> dict[str, Any] | None:
        """One email; None when Instantly no longer has it."""
        try:
            found = await self._call("GET", f"/emails/{email_id}")
        except OutreachRefused as refused:
            if refused.status == 404:
                return None
            raise
        return found if isinstance(found, dict) else None

    async def reply(self, body: dict[str, Any]) -> dict[str, Any]:
        """Send an email as the answer to one already in the inbox. A server
        that failed on the way may have sent it."""
        try:
            found = await self._call(
                "POST", "/emails/reply", body=body, timeout=REPLY_TIMEOUT_S
            )
        except OutreachRefused as refused:
            if refused.status >= 500:
                raise OutreachUnreachable(refused.message) from refused
            raise
        return found if isinstance(found, dict) else {}
