"""Run once: a LiveKit inbound trunk for the line's user and a dispatch rule to your agent.

Needs LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET.
"""

import asyncio
import os

from livekit import api

LINE_USER = os.environ["SIPLINE_USER"]  # the same value the FastAPI app uses
AGENT_NAME = "front-desk"  # the agent_name your agent registers with
# Your host's fixed public IP, or a placeholder the app replaces (SIPLINE_LIVEKIT_TRUNK).
ALLOWED = os.environ.get("ALLOWED_ADDRESS", "192.0.2.1/32")


async def main() -> None:
    async with api.LiveKitAPI() as lk:
        trunk = await lk.sip.create_inbound_trunk(
            api.CreateSIPInboundTrunkRequest(
                trunk=api.SIPInboundTrunkInfo(
                    name="sipline",
                    numbers=[LINE_USER],
                    allowed_addresses=[ALLOWED],
                    include_headers=api.SIPHeaderOptions.SIP_ALL_HEADERS,
                )
            )
        )
        await lk.sip.create_dispatch_rule(
            api.CreateSIPDispatchRuleRequest(
                name="sipline",
                trunk_ids=[trunk.sip_trunk_id],
                rule=api.SIPDispatchRule(
                    dispatch_rule_individual=api.SIPDispatchRuleIndividual(
                        room_prefix="call-"
                    )
                ),
                room_config=api.RoomConfiguration(
                    agents=[api.RoomAgentDispatch(agent_name=AGENT_NAME)]
                ),
            )
        )
        print("SIPLINE_LIVEKIT_TRUNK =", trunk.sip_trunk_id)


if __name__ == "__main__":
    asyncio.run(main())
