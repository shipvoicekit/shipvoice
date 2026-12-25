---
name: shipvoice-add-plugin
description: Connect a LiveKit agent to a calendar, CRM, email or messaging service with a ShipVoice plugin. Use for Cal.com, Google Calendar, Setmore, Attio, Zoho Bigin, Twilio texts, Gmail, Slack, Teams, Discord, Photon (iMessage), Treg or Instantly, or when someone says "let my agent book appointments", "send a text after the call", "update my CRM from the call". Not for memory or documents (use shipvoice-memory-knowledge), not for answering a phone number (use shipvoice-any-sfu or LiveKit SIP), not for a service with no plugin (use shipvoice-build-plugin).
license: MIT
---

# Add a plugin

## Goal

The agent can do one new job on a real service, with keys that are proven to work, and it tells callers only what really happened.

## Before you start

Read `.agents/shipvoice.md` if it exists. If it doesn't, find the entrypoint, the package manager and the time zone yourself, and offer the shipvoice-setup skill at the end.

You need: which service, which agent file, and the business's time zone for anything with dates. Ask only for what you can't find.

## 1. Pick the plugin and read its page

| Job | Extra | Tools the agent gets |
| - | - | - |
| Calendar | `calcom`, `google-calendar`, `setmore` | find free slots, book, find, move and cancel an appointment |
| CRM | `attio`, `bigin` | find, create and move a deal, update a contact. Bigin also creates tasks |
| Text messages | `twilio` | send a text, check its status |
| Email | `gmail` | send an email |
| Message the team | `slack`, `teams`, `discord` | take a message |
| iMessage | `photon` | send, read recent, check a message |
| Look up people and companies | `treg` | paid lookups, within a limit you set |
| Email campaigns | `instantly` | add leads, stop a lead |

`meta-leads` and `github` give an agent no tools. They are for ShipVoice Pro.

Read the page first: `https://docs.shipvoice.dev/plugins/<extra>.md`. It has the exact variables and how to get each key. No page there? Read `docs/plugins/<module>.md` in https://github.com/shipvoicekit/shipvoice.

## 2. Install

```bash
uv add "shipvoice[calcom]"
```

or `pip install "shipvoice[calcom]"`.

## 3. Ask for the keys

Tell the person which variables to set and where to find each value. They type the values into `.env` themselves. Don't ask them to paste a key into the chat, and never print one.

Variables follow one pattern, `SHIPVOICE_<PLUGIN>_<FIELD>`, such as `SHIPVOICE_CALCOM_API_KEY`. Add the names, with no values, to `.env.example`, and check that `.env` is in `.gitignore`.

Gmail and Google Calendar need a fresh access token for each call, from the person's own Google sign-in. Follow the `google_token()` helper on the Google Calendar page. A token in `.env` stops working within the hour.

## 4. Add the tools

Build them inside the entrypoint, once per call:

```python
from shipvoice.plugins.calcom import plugin
from shipvoice.sdk.livekit import tools


@server.rtc_session()
async def entrypoint(ctx: JobContext):
    agent = Agent(
        instructions="You book cleanings for a dental office.",
        tools=tools(plugin, zone="America/Toronto"),
    )
```

- Limits are counted per call. Tools built once for the whole process run out across callers.
- Set `zone`. Without it, times are in UTC.
- Two plugins: `tools=[*tools(calcom, zone=zone), *tools(slack)]`, with each `plugin` imported under its own name.
- If the agent already has tools, add these to the list. Keep the others.
- An `Agent` subclass passes them on: `super().__init__(instructions=..., tools=tools(plugin, zone=zone))`.

Don't describe the tools again in the instructions. They carry their own rules, such as reading a time back before booking. Add only what the business decides: "Cleanings are 30 minutes. Never book the same day."

## 5. Prove the keys work

**Tools showing up proves nothing.** Cal.com, Slack, Gmail, Attio and Setmore give the agent their tools even with no key set, and the first caller finds out. Run the plugin's own check. It reads the account, and books, sends and changes nothing:

```python
# check_plugin.py
import asyncio
import os

import httpx
from dotenv import load_dotenv
from shipvoice.plugins.calcom import plugin

load_dotenv()


async def main():
    prefix = f"SHIPVOICE_{plugin.id}_".upper()
    values = {
        name.removeprefix(prefix).lower(): value
        for name, value in os.environ.items()
        if name.startswith(prefix) and value
    }
    missing = [f.name for f in plugin.fields if f.required and f.name not in values]
    if missing:
        print("not set:", ", ".join(prefix + name.upper() for name in missing))
        return
    # Slack, Teams and Discord check the webhook under this name.
    values.setdefault("webhook_url", values.get("webhook", ""))
    async with httpx.AsyncClient(timeout=20) as client:
        outcome = await plugin.test(client, values)
    print("ok" if outcome.ok else "failed", "-", outcome.message)


asyncio.run(main())
```

Load the same env file the agent loads. Delete the script when you're done. For Gmail and Google Calendar, pass `{"access_token": google_token()}` as `values` instead. Teams can't be asked without posting, so there the check only looks at the address.

## 6. Try it in a conversation

```bash
python agent.py console --text
```

Ask for something that only reads first: "What's free on Tuesday?" There's no phone number in a console or browser call, so a plugin that needs one can use a stand-in while you test:

```python
from shipvoice.sdk.tools import Call

tools(plugin, zone=zone, call=lambda ctx: Call(caller="+15555550142"))
```

Take the stand-in out afterwards.

**Stop and ask before the first test that books, texts, emails, changes a CRM or spends money.** Say exactly what will happen and to whom. Use the person's own address or number.

## 7. Save and report

Add the plugin, its variable names and the time zone to `.agents/shipvoice.md`. Tell the person what the agent can now do, what you tested, and what you didn't.

## Common mistakes

- `MissingExtra` in the logs: the extra isn't installed. The error has the exact command.
- Treg and Instantly give no tools when a variable is missing. The log line names it.
- "It can't find the appointment I made yesterday." Find, move and cancel know only the bookings made in the same call.
- Twilio sends at most three texts to two numbers in one call.
- Treg bills for lookups. Set `SHIPVOICE_TREG_MAX_USD_PER_CALL` and `SHIPVOICE_TREG_USES` with the person, not for them.
