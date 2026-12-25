---
name: shipvoice-pro-deploy-update
description: Put a ShipVoice Pro install online on Fly.io, AWS, Railway or your own server, and move it to a new release with a backup and a way back. Use when the user says "deploy ShipVoice Pro", "put it on my server", "host it on AWS", "update my install", "a new version is out" or "roll back". Not for a first local install (use shipvoice-pro-install) or for a call that fails (use shipvoice-pro-troubleshoot).
license: MIT
---

# Deploy and update

**Goal:** the install answers at the person's own address on a release they picked, or has moved to a newer one, with a backup behind it.

## Before you start

- You're in the root of the ShipVoice Pro checkout, and `uv run shipvoice doctor` passes.
- The person has four values in the root `.env`: `SHIPVOICE_ADMIN_EMAIL`, `SHIPVOICE_LIVEKIT_URL`, `SHIPVOICE_LIVEKIT_API_KEY` and `SHIPVOICE_LIVEKIT_API_SECRET`. Check that they're set without printing them.
- The person is signed in to the host's own command line tool. Never sign in for them.
- For a published release, a GitHub sign-in that reads packages: `gh auth login -s read:packages`.

Is it already online? Go to **Update an install**.

## 1. Pick where it runs

| Pick | When | You also need |
| - | - | - |
| **Fly.io** | Least to look after | `flyctl`, signed in |
| **AWS** | The client asks for it, or they already use it | The AWS CLI signed in, Node.js, a domain |
| **Your own server** | One machine, backups you hold, ShipVoice AI | A Linux box over SSH with Docker, ports 80 and 443 open, a domain, a bucket for backups |
| **Railway** | They change the code and want it built from there | The Railway CLI, signed in |

Every one of these puts a bill on the person's own account. Say so, and let them pick.

## 2. Look at the plan

Use the newest release from the release notes. `v0.72.0` below is an example.

**Fly.io and your own server** read the `[deploy]` table in `shipvoice.toml`. Fill it in with the person, then:

```bash
uv run shipvoice deploy --plan
```

It changes nothing. Show the person the name, release, domain and where each part runs.

**AWS and Railway** don't read that table and take flags only. `--plan` doesn't cover them, so write out the full command and show it before you run it.

## 3. Deploy

**Stop and ask.** Say what it creates, on which account, and at which address. After a yes, run one of these:

```bash
# Fly.io, or your own server
uv run shipvoice deploy --release v0.72.0

# AWS
uv run shipvoice deploy aws --name <name> --domain <domain> --region <region> --release v0.72.0

# Railway, built from this checkout
uv run shipvoice deploy railway
```

What to expect:

- **DNS:** the console answers at the domain, and the Control Plane at `api.` in front of it. Both need a record. Your own server needs them **before** the deploy. AWS and Fly.io print the records to add.
- **AWS stops the first time** with records that prove the domain. Add them and run the same command again. The first build takes about 20 minutes.
- **The password:** ask the person to set it with `uv run shipvoice admin password --on server` or `--on railway`. On AWS it's in Secrets Manager, under `shipvoice/<name>/admin`. Don't read it into the chat.

## 4. Check it worked

- On your own server: `uv run shipvoice deploy --status`. It shows each service, the certificate and the newest backup.
- `uv run shipvoice login https://<domain>`, then `uv run shipvoice doctor`.
- The person signs in and makes a test call with **Speak now**. The call must then show under **Calls**. That proves the worker and the Control Plane reach each other.

## Update an install

**Online, with the operator MCP server connected:**

1. `read_updates` shows the release it runs, the newest one, and whether it can update.
2. Show the person the release notes in a few lines, **and ask**.
3. `start_update_with_backup` with that version. The backup comes first, then one part at a time. Calls keep going.
4. `read_updates` every minute until it's done. A part that doesn't come up healthy is put back on its own, and the update stops there.

If it stops at the backup, as it does on Fly.io, nothing can back up that database from here. The person takes a backup at their host, ticks **I backed up the database by hand** in **Settings**, **General**, **Updates**, and presses **Update**. Don't do this step for them.

**Back to the old release:** `roll_back_update`, after a yes. The parts go back and the database doesn't, which is safe because updates only add to it.

**On this computer:** `uv run shipvoice update`.

**Railway without the console:** pull the new code, then `uv run shipvoice deploy railway --only backend`, and the same for `dashboard` and `agent`.

## Always ask first

- Every deploy, update and rollback
- `uv run shipvoice restore`, which replaces the server's database. `--drop-old` also deletes the one it replaced, for good
- `uv run shipvoice deploy fly --name <name> --destroy`, which takes the install offline

## Common mistakes

- **Skipping the plan.** It's free, and it catches a wrong name or domain.
- **Changing the name on a second run.** A new name is a second install, with a second bill.
- **Updating in the busiest hour.** Pick a quiet one.
- **Updating right after a release.** Its images take about 20 minutes to come out.
- **Never testing a restore.** Do it once on a spare box before real calls.

## Rules that always apply

- Never ask for a key or password in the chat. The person types it at a hidden prompt, with `uv run shipvoice secret set <name>` or `uv run shipvoice admin password`.
- One yes covers one action at one price. A new action or a new price needs a new yes.
- Callers' names, numbers and transcripts stay in the install. Don't paste them into issues, commits or other tools.
- If a tool or flag here doesn't exist, trust the install: read the MCP tool list, or run `uv run shipvoice --help`. I wrote this for ShipVoice Pro v0.72.0.

## Docs

- Choose where to run: https://docs.shipvoice.dev/deploy/choose
- Updating: https://docs.shipvoice.dev/deploy/updating
- Backups: https://docs.shipvoice.dev/deploy/backups
