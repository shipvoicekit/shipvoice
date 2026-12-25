"""The agent from agent.py in a Cloudflare RealtimeKit meeting (experimental).

Run ``uv run meeting_agent.py meeting-setup`` once, then ``uv run meeting_agent.py``. The
agent joins the meeting in RTK_MEETING_ID, waits for people, and talks with them.
"""

from agent import server

from shipvoice.anysfu.transports import cloudflare

if __name__ == "__main__":
    cloudflare.run_app(server, mode="meeting")
