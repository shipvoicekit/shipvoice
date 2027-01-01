"""The caller's deals and record in a CRM during a call: the same five tools
for every CRM with pipelines (Bigin, Attio and the rest).

find_deal reads the caller's own deals, found by the number they call from;
create_deal opens one at the first stage; move_deal moves one of theirs;
update_contact saves the name and email they give; create_task leaves the team
a task about them, where the CRM keeps tasks.

The sentences are the ones ShipVoice Pro's agents hear. Each tool needs the
caller's number (Call.caller); without it the agent is told to take a message.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from shipvoice.sdk.plugins.crm import CrmRefused, Deal, Session
from shipvoice.sdk.tools import AgentTool, Call, Connection
from shipvoice.sdk.tools.booking import _ADDRESS, _schema, _string, _text
from shipvoice.sdk.tools.caller import caller_number

logger = logging.getLogger("shipvoice.tools.crm")

NO_CRM = "No CRM with pipelines is connected. Offer to take a message."
LOOKUP_SECONDS = 10.0
# Deals opened, details saved and tasks left, together, by one set of tools: build
# the tools once per call.
WRITES_PER_CALL = 5
ENOUGH = "This call has made all the changes it may. Offer to take a message."


@dataclass(frozen=True)
class _Choice:
    """One pipeline and sub-pipeline, with its stages in order."""

    pipeline_id: str
    name: str
    sub: str | None
    stages: tuple[str, ...]


def _said(error: Exception, otherwise: str) -> str:
    """The CRM's own words for a refusal the agent can act on."""
    if isinstance(error, CrmRefused) and str(error):
        return str(error)
    return otherwise


def crm_tools(crm: Any, connection: Connection) -> list[AgentTool]:
    """find_deal, create_deal, move_deal, update_contact and, where the CRM
    keeps tasks, create_task. The caller is found by the number they call from;
    a withheld number finds no one."""
    writes = 0
    lock = asyncio.Lock()

    async def take_write() -> bool:
        """Count one change against this call's limit, before it is made."""
        nonlocal writes
        async with lock:
            if writes >= WRITES_PER_CALL:
                return False
            writes += 1
            return True

    async def session() -> Session:
        opened: Session = await crm.open(connection.http(), connection.values)
        return opened

    async def choices(s: Session) -> list[_Choice]:
        found = await crm.pipelines(connection.http(), s)
        return [
            _Choice(p.external_id, p.name, sub or None, stages)
            for p in found
            for sub, stages in (p.subs or (("", ()),))
        ]

    async def contact(s: Session, phone: str, create: bool) -> str | None:
        if create:
            made: str = await crm.find_or_create(connection.http(), s, phone)
            return made
        finder = getattr(crm, "find_contact", None)
        if finder is None:
            made = await crm.find_or_create(connection.http(), s, phone)
            return made
        found: str | None = await finder(connection.http(), s, phone, LOOKUP_SECONDS)
        return found

    async def theirs(s: Session, phone: str) -> list[Deal]:
        who = await contact(s, phone, create=False)
        if who is None:
            return []
        every: list[Deal] = await crm.deals(connection.http(), s, None)
        return [d for d in every if d.contact == who]

    async def find_deal(args: Mapping[str, Any], call: Call) -> str:
        caller = caller_number(call.caller)
        if caller is None:
            return "Deals cannot be read on this call. Offer to take a message."
        try:
            s = await session()
            found = await theirs(s, caller)
            names = {c.pipeline_id: c.name for c in await choices(s)}
        except Exception as error:
            logger.exception("[find_deal] could not read")
            return _said(
                error, "Their deals could not be read. Offer to take a message."
            )
        if not found:
            return "No deal is open for this number."
        said = "; ".join(
            f"{d.name}: {names.get(d.pipeline or '', 'pipeline')}"
            + (f", {d.sub_pipeline}" if d.sub_pipeline else "")
            + f", at {d.stage} (deal_id {d.external_id})"
            for d in found
        )
        return f"Their deals: {said}. Never read the deal_id aloud."

    async def create_deal(args: Mapping[str, Any], call: Call) -> str:
        caller = caller_number(call.caller)
        if caller is None:
            return "A deal cannot be opened on this call. Offer to take a message."
        name = _text(args, "name")[:200]
        pipeline = _text(args, "pipeline").lower()
        sub = _text(args, "sub_pipeline").lower()
        try:
            s = await session()
            every = await choices(s)
            if not every:
                return "No pipelines are read from the CRM yet."
            wanted = [
                c
                for c in every
                if (not pipeline or pipeline in c.name.lower())
                and (not sub or (c.sub or "").lower() == sub)
            ]
            chosen = wanted[0] if wanted else None
            if chosen is None or not chosen.stages:
                return (
                    "No pipeline has that name. They are: "
                    + ", ".join(c.name + (f", {c.sub}" if c.sub else "") for c in every)
                    + "."
                )
            if not await take_write():
                return ENOUGH
            who = await contact(s, caller, create=True)
            await crm.create_deal(
                connection.http(),
                s,
                name=name,
                contact=who,
                pipeline=chosen.pipeline_id,
                sub_pipeline=chosen.sub or "",
                stage=chosen.stages[0],
            )
        except Exception as error:
            logger.exception("[create_deal] not opened")
            return _said(
                error, "The deal could not be opened. Offer to take a message."
            )
        return f"Opened {name} at {chosen.stages[0]}."

    async def move_deal(args: Mapping[str, Any], call: Call) -> str:
        caller = caller_number(call.caller)
        if caller is None:
            return "A deal cannot be moved on this call. Offer to take a message."
        stage = _text(args, "stage")
        try:
            s = await session()
            mine = {d.external_id: d for d in await theirs(s, caller)}
            deal = mine.get(_text(args, "deal_id"))
            if deal is None:
                return "That deal is not the caller's."
            stages = next(
                (
                    c.stages
                    for c in await choices(s)
                    if c.pipeline_id == deal.pipeline
                    and (c.sub or None) == (deal.sub_pipeline or None)
                ),
                None,
            )
            if stages is not None and stage not in stages:
                return (
                    f"{stage} is not a stage of {deal.name}. The stages are: "
                    + ", ".join(stages)
                    + "."
                )
            await crm.move_deal(
                connection.http(),
                s,
                deal.external_id,
                stage=stage,
                sub_pipeline=deal.sub_pipeline,
            )
        except Exception as error:
            logger.exception("[move_deal] not moved")
            return _said(error, "The deal could not be moved. Offer to take a message.")
        return f"Moved {deal.name} to {stage}."

    async def update_contact(args: Mapping[str, Any], call: Call) -> str:
        caller = caller_number(call.caller)
        if caller is None:
            return (
                "Their details cannot be saved on this call. Offer to take a message."
            )
        name = " ".join(
            v for v in (_text(args, "first_name"), _text(args, "last_name")) if v
        )[:100]
        email = _text(args, "email")[:100]
        if not name and not email:
            return "Give a name or an email to save."
        if email and not _ADDRESS.match(email):
            return f"{email} is not an email address. Ask again."
        changes: dict[str, str] = {}
        if name:
            changes["name"] = name
        if email:
            changes["email"] = email
        if not await take_write():
            return ENOUGH
        try:
            s = await session()
            who = await contact(s, caller, create=True)
            await crm.update_contact(
                connection.http(), s, who, crm.person_fields(changes)
            )
        except Exception as error:
            logger.exception("[update_contact] not saved")
            return _said(
                error, "Their details could not be saved. Offer to take a message."
            )
        return "Saved on their record."

    async def create_task(args: Mapping[str, Any], call: Call) -> str:
        caller = caller_number(call.caller)
        if caller is None:
            return "A task cannot be left on this call. Offer to take a message."
        due = _text(args, "due_date") or None
        if due:
            try:
                datetime.strptime(due, "%Y-%m-%d")
            except ValueError:
                return f"{due} is not a date. Give it as year-month-day."
        if not await take_write():
            return ENOUGH
        try:
            s = await session()
            who = await contact(s, caller, create=True)
            await crm.create_task(
                connection.http(),
                s,
                contact=who,
                subject=_text(args, "subject")[:200],
                due_date=due,
                description=None,
            )
        except Exception as error:
            logger.exception("[create_task] not left")
            return _said(error, "The task could not be left. Offer to take a message.")
        return "The team has it. Tell the caller someone will follow up."

    found = [
        AgentTool(
            "find_deal",
            "The caller's own deals (their matters or cases), found by the number"
            " they call from: each one's name, pipeline and stage. Use it before"
            " moving one.",
            _schema({}),
            find_deal,
        ),
        AgentTool(
            "create_deal",
            "Open a new deal (a matter or case) for the caller, at the first stage.",
            _schema(
                {
                    "name": _string(
                        "A few words on what it is about, with the caller's name."
                    ),
                    "pipeline": _string(
                        "The pipeline's name the business uses; empty for the first."
                    ),
                    "sub_pipeline": _string(
                        "The sub-pipeline's name; empty for the first."
                    ),
                },
                ("name",),
            ),
            create_deal,
        ),
        AgentTool(
            "move_deal",
            "Move one of the caller's deals to another stage of its sub-pipeline.",
            _schema(
                {
                    "deal_id": _string("From find_deal."),
                    "stage": _string(
                        "The stage's name as find_deal or the business names it."
                    ),
                },
                ("deal_id", "stage"),
            ),
            move_deal,
        ),
    ]
    if hasattr(crm, "update_contact") and hasattr(crm, "person_fields"):
        found.append(
            AgentTool(
                "update_contact",
                "Save the caller's name and email on their record in the CRM. Use it"
                " once the caller has said them. Read an email back to them before"
                " saving it. Leave out what they did not give.",
                _schema(
                    {
                        "first_name": _string("The caller's first name."),
                        "last_name": _string("The caller's last name."),
                        "email": _string("The caller's email, read back to them."),
                    }
                ),
                update_contact,
            )
        )
    if hasattr(crm, "create_task"):
        found.append(
            AgentTool(
                "create_task",
                "Leave the business's team a task about the caller, such as a"
                " callback or something to send them.",
                _schema(
                    {
                        "subject": _string(
                            "What the team should do, in a few words with the"
                            " caller's name."
                        ),
                        "due_date": _string(
                            "The day it is due as year-month-day, when the caller"
                            " agreed one."
                        ),
                    },
                    ("subject",),
                ),
                create_task,
            )
        )
    return found
