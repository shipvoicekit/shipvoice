---
name: shipvoice-pro-troubleshoot
description: Find out why a ShipVoice Pro install or call isn't working and fix it with one safe change at a time. Use when the user says "my agent doesn't answer", "dead air", "the console is empty", "the deploy failed", "the update is stuck", "it's slow" or pastes a shipvoice error. Not for an agent that answers but says the wrong thing (use shipvoice-pro-test-improve).
license: MIT
---

# Troubleshoot an install

**Goal:** you've named the cause with proof, made one change the person agreed to, and the thing that failed now works.

Look first and change nothing. Nothing in steps 1 to 3 changes the install.

## 1. Ask three questions

What happened, when, and on which install (this computer, or an address)? Ask for the last line of any error. ShipVoice's errors end with what to do next.

## 2. Check the install

From the root of the checkout:

```bash
uv run shipvoice doctor --json
```

Look at what's marked as blocking first. For an install that's online:

```bash
uv run shipvoice login https://<domain>   # the person approves it in their browser
uv run shipvoice doctor --json
uv run shipvoice deploy --status           # your own server only
```

## 3. Check the call

This part needs the operator MCP server. If it isn't connected, the person finds the setup in **Settings**, **Developers**, **MCP server**. Start with `whoami`. A 403 means the token or role doesn't allow it, so ask for a wider one.

| Tool | What it tells you |
| - | - |
| `list_calls`, `get_call` | Whether the call arrived, and where it stopped |
| `response_speed` | Which part is slow: hearing, thinking or speaking |
| `get_telephony` | Each number, the agent that answers it, and whether LiveKit agrees |
| `telephony_status` | Whether calls in and out are set up at all |
| `read_agency_key_status`, `read_integration` | Whether a key or a service is connected |
| `read_updates` | The release, and where an update stopped |

## 4. Match the cause

| What you see | Usual cause | Fix |
| - | - | - |
| Calls work, but the console stays empty | `AGENT_SERVICE_TOKEN` on the backend and `SHIPVOICE_BACKEND_API_TOKEN` on the worker differ | Make them the same value |
| The phone connects, then silence | The number's dispatch rule names another worker than `SHIPVOICE_APP_NAME` | Make the two names match. `SHIPVOICE_AGENT_NAME` is the spoken name and has nothing to do with it |
| Texts are never answered | The part that answers texts isn't running | Deploy with `--messaging`, or `--workers` on Railway |
| A test run never starts | The part that runs tests isn't running | On Railway deploy with `--workers`. Elsewhere, look at its service |
| "points to nowhere (no A record)" | A DNS record is missing | Add one for the domain and one for `api.` in front of it |
| No certificate after 10 minutes | Ports 80 and 443 are closed | Open them to the internet |
| The backend won't start and names a `change-me` value | A default secret is still there | Set a real one |
| No new releases show up | The update source isn't connected | The person connects it in **Settings**, **General**, **Updates** |
| The update stopped at the backup | That host can't make a backup from here | The person backs up by hand and confirms it in the console |

No match? Say what you checked and what's still open. Don't guess.

## 5. Say it before you change it

> The number reaches LiveKit, but its rule names `old-agent` and your worker is `shipvoice-agent`. That's why callers hear nothing. I'd sync the rule. It takes effect at once on live calls. Shall I?

One cause, the proof, one change, and what it touches. Then wait for a yes.

When you compare two secrets, never print them. Compare a hash on each side, or ask the person to look.

## 6. Check it worked

Repeat exactly what failed: phone the number, load the page, start the run. `doctor` passing isn't enough on its own. If it still fails, undo your change before you try another.

## Always ask first

- `sync_telephony`, because it rewrites the dispatch rules real calls use
- Restarting a service, and `roll_back_update`
- `uv run shipvoice reset` and `uv run shipvoice restore`. Both replace data, and neither is a first fix
- Sending a log or `doctor` output to anyone. Read it first and take out names, numbers and keys

## Common mistakes

- **Changing three things at once.** You won't know what fixed it.
- **Reinstalling.** It's almost always one value or one record.
- **Reading a whole `.env` or log into the chat.** Search for the one line you need.
- **Calling it fixed because the error is gone.** Repeat the step that failed.

## Rules that always apply

- Never ask for a key or password in the chat. The person types it at a hidden prompt, with `uv run shipvoice secret set <name>` or `uv run shipvoice admin password`.
- One yes covers one action at one price. A new action or a new price needs a new yes.
- Callers' names, numbers and transcripts stay in the install. Don't paste them into issues, commits or other tools.
- If a tool or flag here doesn't exist, trust the install: read the MCP tool list, or run `uv run shipvoice --help`. I wrote this for ShipVoice Pro v0.72.0.

## Docs

- Troubleshooting: https://docs.shipvoice.dev/deploy/troubleshooting
- Telephony: https://docs.shipvoice.dev/integrations/telephony
