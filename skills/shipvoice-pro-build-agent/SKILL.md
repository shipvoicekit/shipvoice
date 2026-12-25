---
name: shipvoice-pro-build-agent
description: Build a working voice agent in a ShipVoice Pro install from a plain description of the job. Use when the user says "build me a receptionist", "make an agent for this client", "change what my agent says", "add booking" or "add our website to its knowledge". Works through the operator MCP server. Not for the free Python package (use shipvoice-setup) and not for testing or fixing (use shipvoice-pro-test-improve).
license: MIT
---

# Build an agent

**Goal:** an agent that does the job the person described, tried once, and put live only after they say so.

## Before you start

You need the operator MCP server of the person's install. If its tools are missing, ask the person to open **Settings**, **Developers**, **MCP server** in their console, make a token, and copy the ready-made setup for their coding agent. The token goes in `SHIPVOICE_TOKEN` on their machine, never in the chat.

Call `whoami` first. A token has up to three permissions: **Read** (always), **Build** (change things, spends nothing) and **Run** (test runs, tool runs, going live, updates). A 403 means the token or the person's role doesn't allow it. Say which one is missing and ask for a wider token. Don't look for a way around it.

If the person has more than one install connected, say which one you're about to change.

## 1. Understand the job

Get these five from the person or their website. Ask only for what's missing, in one message:

1. Which business, and what do people call about?
2. What should the agent finish on the call (book, take a message, answer questions)?
3. When should a person take over, and who?
4. What must it never say or do?
5. What's the first line it says?

## 2. Look before you build

- `list_clients` finds the client (a client is a project). No client yet? Use `shipvoice-pro-add-client`.
- `list_agents` shows what's there. Every new client starts with one agent, so you may only need to change it.

## 3. Prepare what the agent needs

**Tools.** `list_tools` shows what exists. `add_tool` adds one. Booking and CRM tools need the service connected first: check `list_integrations`.

**Knowledge.** `read_knowledge_setup` says whether it's on, and `turn_on_knowledge` turns it on. Then:

- `add_knowledge_text` for facts the person gives you, like opening hours.
- `read_website_into_knowledge` for their site. **Ask first**, it uses paid models.

**Voice.** `list_voices` shows the choices. Suggest one and say why.

## 4. Write the agent

**Changing an agent:** `get_agent`, edit the config you got back, then `save_agent` with the **whole** config. This saves a new version and doesn't change what callers hear.

**A new agent:** `new_agent_config` gives a starting config. Edit it, show the person the instructions and the first line, then `create_agent`.

**Stop and ask before `create_agent`.** The first version of a new agent is in production at once. That's safe while no phone number points at it, so don't route a number yet.

Write the instructions like you'd brief a new receptionist: short sentences, one rule per line. Say when to use each tool, when to transfer, and what to do when it doesn't know. Something like:

```text
You answer calls for Brightsmile Dental.
Book, move and cancel cleanings and checkups.
Before you offer a time, check the calendar and give two options.
Read the booking back before you confirm it.
For pain, swelling or bleeding, transfer the caller to the front desk.
Never give medical advice or quote prices.
```

## 5. Try it

- Ask the person to open the agent and click **Speak now**. It opens on the newest saved version.
- `run_tool` tries one tool on its own. **Ask first:** it's a real run, so a booking tool makes a real booking and a paid service charges for it.
- For more than a quick try, use `shipvoice-pro-test-improve`.

## 6. Put it live

`promote_agent_version` moves a version to `staging` or `production`.

**Stop and ask before `production`.** Say what changes for callers, in one or two lines. Staging is the place to test first.

## Check it worked

`list_agent_versions` shows the version you saved, and `get_agent` shows what's in it. Tell the person which version is live and which one is waiting.

**To go back:** `restore_agent_version` with the older version, then `promote_agent_version` to production, with the same yes as before.

## Always ask first

- `create_agent`, and promoting to `production`
- `read_website_into_knowledge` and `run_tool`
- `archive_agent`, because its numbers stop being answered

## Common mistakes

- **Sending only the part you changed to `save_agent`.** It takes the whole config. Read it, edit it, send all of it.
- **Saying "it's live" after a save.** A save is a new version, not a release.
- **Making up facts.** If you don't know the price or the hours, ask, or tell the agent to take a message.
- **Building several agents when one would do.** Start with one, and split it only when a real call shows you need to.

## Rules that always apply

- Never ask for a key or password in the chat. `ask_for_agency_keys` and `ask_for_integration_keys` give a link where the person pastes it themselves.
- One yes covers one action at one price. A new action or a new price needs a new yes.
- Callers' names, numbers and transcripts stay in the install. Don't paste them into issues, commits or other tools.
- If a tool or flag here doesn't exist, trust the install: read the MCP tool list, or run `uv run shipvoice --help`. I wrote this for ShipVoice Pro v0.72.0.

## Docs

- Your first agent: https://docs.shipvoice.dev/build/first-agent
- Test calls: https://docs.shipvoice.dev/build/test-calls
