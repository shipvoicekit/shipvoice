---
name: shipvoice-pro-add-client
description: Add a new client to a ShipVoice Pro install and get their phone line answered, with their services, email limits, people and billing in place. Use when the user says "I signed a new client", "add a client", "onboard this business", "connect their number" or "invite my client". Works through the operator MCP server and says which steps are done in the console. Not for writing the agent itself (use shipvoice-pro-build-agent).
license: MIT
---

# Add a client

**Goal:** the client has their own project, a tested agent answers their number, and the right people can sign in.

## Before you start

You need the operator MCP server of the person's install. If its tools are missing, ask the person to open **Settings**, **Developers**, **MCP server** in their console, make a token, and copy the ready-made setup for their coding agent. The token goes in `SHIPVOICE_TOKEN` on their machine, never in the chat.

Call `whoami` first. A token has up to three permissions: **Read** (always), **Build** (change things, spends nothing) and **Run** (test runs, tool runs, going live, updates). A 403 means the token or the person's role doesn't allow it. Say which one is missing and ask for a wider token. Don't look for a way around it.

If the person has more than one install connected, say which one you're about to change.

## Who does what

You can do most of this. Four things are left to the person in the console on purpose, because they cost money or use keys:

| The person does this | Where |
| - | - |
| Give the client its own LiveKit project | **Settings**, **Project**, **Details** |
| Buy or bring a phone number | **Integrations**, **Twilio**, or **Settings**, **Project**, **Phone numbers** |
| Set who pays, the monthly minutes and calls at once | **Settings**, **Project**, **Billing** |
| Delete or archive a client | **Settings**, **Project**, **Details** |

## 1. Collect the facts

Ask in one message: the business name, opening hours and time zone, what callers want, who takes urgent calls, which calendar or CRM they use, and who needs to sign in.

## 2. Create the client

`list_clients` first, so you don't make it twice. Then `create_client` with the name. Its agents, numbers, calls and contacts stay apart from every other client's.

**Stop and hand over:** if this client gets its own LiveKit project, the person adds it now, before any numbers. I recommend it.

## 3. Build the agent

Use `shipvoice-pro-build-agent`. Put the opening hours, the greeting and who takes urgent calls in **this client's agent**.

Be careful with `set_business_hours`, `set_greeting` and `set_on_call_number`. They don't take a client: they change the hours, greeting and on-call number of the **whole install**. On an install with more than one client, don't use them for one of them.

## 4. Connect their services

`list_integrations` shows what's there. For each one they need:

- A service with a key: `ask_for_integration_keys` gives a link. The person or the client pastes the key there.
- A service with a sign-in, like Google: `start_sign_in` gives a link.
- `read_integration` tells you when it's connected.

**Ask before `test_integration`.** For some services the test sends a real message.

## 5. Set the email limits

`read_limits` and `save_limits` control how much this client's agents may email: addresses per call, emails per call and emails per hour. They are **not** a spending limit. For that, the person sets **Minutes a month** in **Billing**, with **Alert me** or **Stop new calls**.

## 6. Test before the phone

Run the scenarios with `shipvoice-pro-test-improve`. Don't point a real number at an agent nobody has tested.

## 7. Connect the number

The person buys or brings the number in the console. After that:

- `route_number` sends a number to an agent, and `set_number_agent` changes which agent answers.
- `get_telephony` for this client shows each number and whether LiveKit agrees.

**Ask first if the number already takes calls.** Say what answers it today and what will answer it after.

## 8. Bring in the people

`send_invite` emails an invite. **Read the address and the role back and wait for a yes**, because the email goes out at once. Roles are owner, builder, manager, agent and specialist. Give each person the smallest one that works.

Use an invite, not `create_login`. That one returns a one-time password into this chat. If the person can't receive email, they can make the login in the console.

## Check it worked

1. `read_client` shows the client.
2. `get_telephony` shows the number, the right agent, and nothing waiting for a sync.
3. **The person phones the number** and the agent answers. Then `list_calls` shows that call under this client.

You're not done until step 3. Ask them to call.

## Common mistakes

- **Working on the wrong client.** Repeat the client's name before every change.
- **Forgetting who pays.** A client made without a Stripe customer isn't billed. Remind the person.
- **Texting from a new US number.** A local US number delivers no texts until its A2P 10DLC registration is done.
- **Telling the client it's live before a real call.** A test call in the console doesn't use the phone line.

## Rules that always apply

- Never ask for a key or password in the chat. `ask_for_agency_keys` and `ask_for_integration_keys` give a link where the person pastes it themselves.
- One yes covers one action at one price. A new action or a new price needs a new yes.
- Callers' names, numbers and transcripts stay in the install. Don't paste them into issues, commits or other tools.
- If a tool or flag here doesn't exist, trust the install: read the MCP tool list, or run `uv run shipvoice --help`. I wrote this for ShipVoice Pro v0.72.0.

## Docs

- Clients and projects: https://docs.shipvoice.dev/monetize/clients
- Telephony: https://docs.shipvoice.dev/integrations/telephony
