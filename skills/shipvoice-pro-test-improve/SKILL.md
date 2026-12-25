---
name: shipvoice-pro-test-improve
description: Test a ShipVoice Pro agent with scenarios, read why it failed, and fix it, including from real calls. Use when the user says "test my agent", "run the scenarios", "why did that call go wrong", "make my agent better" or "is it ready to go live". Works through the operator MCP server. Not for building a new agent (use shipvoice-pro-build-agent) or for a broken install (use shipvoice-pro-troubleshoot).
license: MIT
---

# Test and improve an agent

**Goal:** the person knows how many scenarios pass, why the rest fail, and has one tested fix ready to approve.

## Before you start

You need the operator MCP server of the person's install. If its tools are missing, ask the person to open **Settings**, **Developers**, **MCP server** in their console, make a token, and copy the ready-made setup for their coding agent. The token goes in `SHIPVOICE_TOKEN` on their machine, never in the chat.

Call `whoami` first. A token has up to three permissions: **Read** (always), **Build** (change things, spends nothing) and **Run** (test runs, tool runs, going live, updates). A 403 means the token or the person's role doesn't allow it. Say which one is missing and ask for a wider token. Don't look for a way around it.

If the person has more than one install connected, say which one you're about to change.

## 1. Pick the agent and its scenarios

`list_agents`, then `list_scenarios` for that agent.

A scenario is one made-up caller: who they are, what they want, and what must happen. Three to eight good ones beat thirty vague ones. Cover the main job, one thing the agent must refuse, one handoff to a person, and one confused or impatient caller.

If there are fewer than three:

- Write them with the person and save them with `add_scenario`. This is free.
- Or `draft_scenarios` writes up to five for you. **It costs money, so ask first.** They come back as drafts and aren't saved. Show them, then save the ones the person likes with `add_scenario`.

Each check should be something you can point at in the call, like "reads the booking back before confirming". Change a scenario with `save_scenario`.

## 2. Ask before you spend

`estimate_test_run` gives the price. Show it in one line:

> 8 scenarios by voice, about $0.42 in total. Shall I run it?

**Wait for a clear yes.** Then `start_test_run` with the estimate the person agreed to in `acknowledged_cost_usd`. Set `confirmed_by_person` to true only because they really said yes. A text run is quicker and leaves out the voice, so use it while you tune the instructions, and use voice before going live.

If the start is refused because the price moved, get a new estimate and ask again.

## 3. Read the result

`read_test_run` about once a minute until it's done. `abort_test_run` stops it.

Report it like this, with the agent's own words as evidence:

> 7 of 8 passed. "Caller wants a price" failed: the agent said "around ninety dollars", and it's told never to quote prices.

"Inconclusive" or "not graded" means the test couldn't decide. It isn't a failure. Say so and offer to run it again.

## 4. Fix one thing

Look for the cause that explains the most failures. Suggest **one** change, show the exact words before and after, and wait for a yes.

Then `get_agent`, edit, and `save_agent` with the whole config. Nothing changes for callers yet.

Some clients have a setting that runs text tests on every save. Check `read_testing_settings`, so a save doesn't spend money by surprise.

## 5. Run all of them again

Run every scenario, not only the one that failed, because a fix often breaks something else. That's a new run at a new price, so it needs a new yes.

Stop after three rounds without progress and tell the person what you think is really wrong. It's often a missing tool or a missing fact, and no wording fixes that.

## 6. Learn from real calls

1. `list_calls` finds the call, and `get_call` reads it.
2. Say what went wrong, with the moment it happened.
3. `draft_scenario_from_call` turns it into a scenario, so it can't come back quietly. **It costs money, so ask first.** Take out the caller's real name and number before you save it.
4. Fix it with steps 4 and 5.

## Check it worked

The last full run passes on the version you want to release, and you can name that version. Going live is a separate yes: `promote_agent_version` to `production`.

## Always ask first

- `start_test_run`, every time, with the price
- `draft_scenarios` and `draft_scenario_from_call`
- `save_agent` with a changed instruction, and any promotion

## Common mistakes

- **Making the scenario easier so it passes.** Change a scenario only when it asked for the wrong thing, and say so.
- **Changing five things at once.** You won't know which one helped.
- **Starting a second run while one is going.** Check `list_test_runs` first.
- **A run that never starts.** The part that runs tests isn't running on the install. Use `shipvoice-pro-troubleshoot`.

## Rules that always apply

- Never ask for a key or password in the chat. `ask_for_agency_keys` and `ask_for_integration_keys` give a link where the person pastes it themselves.
- One yes covers one action at one price. A new action or a new price needs a new yes.
- Callers' names, numbers and transcripts stay in the install. Don't paste them into issues, commits or other tools.
- If a tool or flag here doesn't exist, trust the install: read the MCP tool list, or run `uv run shipvoice --help`. I wrote this for ShipVoice Pro v0.72.0.

## Docs

- Scenarios: https://docs.shipvoice.dev/build/scenarios
- Runs: https://docs.shipvoice.dev/build/runs
