---
name: shipvoice-pro-install
description: Install ShipVoice Pro on this computer, from the download to a first call with an agent. Use when the user says "install ShipVoice Pro", "set up my agency", "I just bought Pro", "run Pro locally" or has a fresh shipvoice-pro checkout. Not for the free Python package (use shipvoice-setup) and not for putting Pro on a server (use shipvoice-pro-deploy-update).
license: MIT
---

# Install ShipVoice Pro

**Goal:** the console is open on this computer, and the person has talked to an agent and heard it answer.

## Before you start

Check these three and say plainly what's missing:

```bash
docker info > /dev/null && echo "Docker is running"
uv --version
git --version
```

The person also needs a LiveKit project. LiveKit Cloud is the quickest. They need its URL, API key and API secret, but you never need to see them.

## 1. Get the code

Buyers have access to the private repository:

```bash
git clone https://github.com/shipvoicekit/shipvoice-pro.git my-agency
cd my-agency
```

If the clone is refused, the person's GitHub account isn't on the subscriber list yet. They can sign in at https://app.shipvoice.dev and download it there instead. Unzip it into its own folder.

Every command below runs from the root of this folder.

## 2. Install the command

```bash
uv sync
uv run shipvoice --help
```

## 3. Run the setup

**Stop here and hand over.** `init` asks for keys, so ask the person to run it in their own terminal:

```bash
uv run shipvoice init
```

It checks every key with its vendor before it writes anything, then starts the install and prints the console's address and a one-time password. The password is shown once and is replaced at first sign-in.

If the person already filled in the root `.env` themselves, you can run it for them. This reads the file without showing it to you:

```bash
uv run shipvoice init --from .env --yes --json
```

It stops and names any answer that's missing. Pass on the name, not the value. When you run it this way, the person sets their password with `uv run shipvoice admin password`.

## 4. Make the first call

Ask the person to:

1. Open the console's address and sign in.
2. Open **Agents** and pick the agent.
3. Click **Speak now**. The first time, it asks where test calls run. Pick **This machine** and click **Run on This machine**.
4. Click **Start** and talk, or type if there's no microphone.

## 5. Check it worked

```bash
uv run shipvoice doctor --json
```

It exits with 0 when nothing blocks the install. Checks marked "not needed yet" are fine. You're done when `doctor` passes **and** the person tells you they heard the agent. You can't hear it for them, so ask.

## Everyday commands

| Command | What it does |
| - | - |
| `uv run shipvoice up` | Rebuilds and starts everything |
| `uv run shipvoice down` | Stops everything. The database and `.env` files stay |
| `uv run shipvoice doctor` | Says what's missing |

## Always ask first

- **`uv run shipvoice reset`** deletes every agent, call and login on this computer. `--all` also deletes the root `.env` with the keys in it. Never add `--yes` unless the person has clearly said yes to losing them.

## Common mistakes

- **Reading or committing `.env`.** Check for a value with `grep -c '^NAME=.' .env`, which prints a count and not the key.
- **Running `init` again when something breaks.** Run `doctor` first. It names the one thing to fix.
- **Using `reset` to fix an error.** It's for starting over, not for repairs.
- **Docker isn't running.** Most first failures are this one.

## Rules that always apply

- Never ask for a key or password in the chat. The person types it at a hidden prompt, with `uv run shipvoice secret set <name>` or `uv run shipvoice admin password`.
- One yes covers one action at one price. A new action or a new price needs a new yes.
- Callers' names, numbers and transcripts stay in the install. Don't paste them into issues, commits or other tools.
- If a tool or flag here doesn't exist, trust the install: read the MCP tool list, or run `uv run shipvoice --help`. I wrote this for ShipVoice Pro v0.72.0.

## Next

- Build an agent for a real business: `shipvoice-pro-build-agent`
- Something broke: `shipvoice-pro-troubleshoot`
- Docs: https://docs.shipvoice.dev/install
