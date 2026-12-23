"""An email campaign during a call, for every outreach service (Instantly
first): <id>_add_leads adds the caller to the campaign, and <id>_stop_lead
takes a person out of it.

The builder fixes the campaign, in the 'campaign' value or
SHIPVOICE_<ID>_CAMPAIGN; the model never picks one, and no tool starts,
pauses or changes a campaign. Without a campaign there are no tools. The key
comes the usual way, SHIPVOICE_<ID>_API_KEY. One set of tools adds at most
two people: build the tools once per call.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Any

from shipvoice.sdk.plugins.outreach import (
    EmailLead,
    Outreach,
    OutreachRefused,
    OutreachUnreachable,
)
from shipvoice.sdk.tools import AgentTool, Call, Connection
from shipvoice.sdk.tools.booking import _schema, _string, _text

logger = logging.getLogger("shipvoice.tools.outreach")

ADDED_PER_CALL = 2
_ADDRESS = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
COULD_NOT = "The email list could not be reached. Offer to have the team follow up."
NOT_AN_ADDRESS = "That is not an email address. Ask the caller to spell it again."


def outreach_tools(outreach: Outreach, connection: Connection) -> list[AgentTool]:
    """Add the caller to the builder's campaign, and take a person out of it."""
    plugin_id = connection.plugin.id
    campaign = connection.setting("campaign")
    if not campaign:
        logger.warning(
            "%s gives no tools: set SHIPVOICE_%s_CAMPAIGN to the campaign callers"
            " may join.",
            plugin_id,
            plugin_id.upper(),
        )
        return []
    added: list[str] = []

    async def add_leads(args: Mapping[str, Any], call: Call) -> str:
        email = _text(args, "email").lower()
        if not _ADDRESS.match(email):
            return NOT_AN_ADDRESS
        if email in added:
            return "They are on the list already. Tell the caller."
        if len(added) >= ADDED_PER_CALL:
            return "This call has added all the people it may. Tell the caller."
        lead = EmailLead(
            email=email,
            first_name=_text(args, "first_name"),
            last_name=_text(args, "last_name"),
            company=_text(args, "company"),
            phone=call.caller or "",
        )
        try:
            client = connection.http()
            session = await outreach.open(client, connection.values)
            taken = await outreach.add_leads(client, session, campaign, [lead])
        except (OutreachRefused, OutreachUnreachable) as error:
            logger.warning("[%s_add_leads] not added: %s", plugin_id, error)
            return f"They could not be added. {COULD_NOT}"
        except Exception:
            logger.exception("[%s_add_leads] not added", plugin_id)
            return f"They could not be added. {COULD_NOT}"
        added.append(email)
        if email not in taken:
            return (
                "They already get emails from the business, so nothing more is"
                " needed. Tell the caller."
            )
        return "Added. Tell the caller the emails will come from the business."

    async def stop_lead(args: Mapping[str, Any], call: Call) -> str:
        email = _text(args, "email").lower()
        if not _ADDRESS.match(email):
            return NOT_AN_ADDRESS
        try:
            client = connection.http()
            session = await outreach.open(client, connection.values)
            await outreach.remove_lead(client, session, campaign, email)
        except (OutreachRefused, OutreachUnreachable) as error:
            logger.warning("[%s_stop_lead] not taken out: %s", plugin_id, error)
            return f"They could not be taken off the list. {COULD_NOT}"
        except Exception:
            logger.exception("[%s_stop_lead] not taken out", plugin_id)
            return f"They could not be taken off the list. {COULD_NOT}"
        return "Done. Tell the caller they will get no more of these emails."

    return [
        AgentTool(
            f"{plugin_id}_add_leads",
            "Add the caller to the business's follow-up emails. Only after they"
            " agree to get them and give their email address, read back to them.",
            _schema(
                {
                    "email": _string("Their email address, read back to them first."),
                    "first_name": _string("Their first name."),
                    "last_name": _string("Their last name, if they gave it."),
                    "company": _string("Their company, if they gave it."),
                },
                ("email",),
            ),
            add_leads,
        ),
        AgentTool(
            f"{plugin_id}_stop_lead",
            "Stop the business's follow-up emails to someone, when they ask to"
            " get no more of them.",
            _schema(
                {"email": _string("The address to stop, read back to them first.")},
                ("email",),
            ),
            stop_lead,
        ),
    ]
