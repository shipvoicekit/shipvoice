---
name: shipvoice-setup
description: Set up ShipVoice, the open source Python toolkit, in a LiveKit agent project. Use when someone says "set up ShipVoice", "add ShipVoice to my agent", "what can ShipVoice do for my agent" or "which ShipVoice parts do I need". Reads the project, recommends the parts that fit, installs them and writes a short project note the other ShipVoice skills read. Not for building a first LiveKit agent (use LiveKit's building-livekit-agents skill) and not for ShipVoice Pro, the paid platform.
license: MIT
---

# Set up ShipVoice

## Goal

The person's LiveKit agent has the ShipVoice parts it needs and still starts. The project has a short note, `.agents/shipvoice.md`, so the other skills don't ask the same questions again.

ShipVoice adds parts to an agent that already exists. It doesn't replace LiveKit Agents.

## 1. Read the project

Look before you ask. Find:

- The entrypoint: the file with `AgentServer` or `cli.run_app`. A project with `WorkerOptions` uses the older style. Most parts work there too, but Any SFU needs `AgentServer`.
- How packages are managed: `uv.lock` or `[tool.uv]` means uv, otherwise pip.
- The Python version and the installed `livekit-agents` version.
- Each `Agent` class: its instructions, its tools, any `llm=` of its own and any `on_user_turn_completed` or `llm_node`.
- The session: a speech-to-text, LLM and text-to-speech pipeline, or a realtime (speech-to-speech) model.
- How callers arrive: a browser, a phone number, or both.
- Which keys are named in `.env.example`. Read names only. Never open, print or copy the values in `.env`.

No LiveKit agent here? Say so and point to `npx skills add livekit/agent-skills` or https://docs.livekit.io/agents/start/voice-ai/. Come back when an agent runs.

Requirements: Python 3.11 or newer. Registers need `livekit-agents` 1.9.1 or newer. Any SFU needs 1.9.2 or newer, below 1.10.

## 2. Recommend parts

Match what the agent's instructions promise with what it can really do. "You book appointments" with no booking tool is a gap.

| The agent needs to | Part | Next skill |
| - | - | - |
| Book, move or cancel appointments | Cal.com, Google Calendar or Setmore plugin | shipvoice-add-plugin |
| Look up or update a customer | Attio or Bigin plugin | shipvoice-add-plugin |
| Text, email or message someone | Twilio, Gmail, Slack or Photon plugin | shipvoice-add-plugin |
| Remember people between calls | Mem0 or Zep | shipvoice-memory-knowledge |
| Answer from documents | Notion or Google Drive, with a vector database | shipvoice-memory-knowledge |
| Speak differently to each caller or mood | Registers | shipvoice-registers |
| Run calls on Daily or Cloudflare | Any SFU | shipvoice-any-sfu |
| Reach a service that isn't listed | Your own plugin | shipvoice-build-plugin |

Suggest one to three parts, with one line on why each fits this agent. Don't suggest everything. If the agent already does the job well, say it needs nothing.

Ask one question: "Shall I add these?" List the accounts each one needs. If the person already named the parts, skip the question.

## 3. Install

Install only the extras you agreed on, in one command:

```bash
uv add "shipvoice[calcom,registers]"
```

```bash
pip install "shipvoice[calcom,registers]"
```

With pip, also add the same line to the project's requirements file. Leave the project's own `livekit-agents` version alone. If the installer can't find versions that work together, show the conflict and stop.

## 4. Write the project note

Create `.agents/shipvoice.md`. Keep it under 40 lines. Names of variables only, never values, phone numbers or customer details.

```markdown
# ShipVoice project note

- Agent: src/agent.py, class FrontDesk, AgentServer, uv
- Job: books cleanings for a dental office in Toronto
- Time zone: America/Toronto
- Model: pipeline (deepgram/nova-3, openai/gpt-4.1-mini, cartesia/sonic-3)
- Callers: phone, on LiveKit SIP
- ShipVoice: 0.18.0, extras calcom, registers
- Variables needed: SHIPVOICE_CALCOM_API_KEY, SHIPVOICE_CALCOM_EVENT_TYPE_ID
- Decided: no memory for now
```

If the file exists, update the lines that changed and keep the rest.

## 5. Check it

```bash
python -c "from importlib.metadata import version; print(version('shipvoice'))"
python src/agent.py --help
```

Use `uv run python` in a uv project. The second command imports the agent without starting it.

Then go on with the skill for the first part.

## Tell the person

What you installed, what each part will do for their callers, which accounts to open next, and where the note is.

## Common mistakes

- Installing extras "in case". Each one adds packages.
- Importing `shipvoice.plugins.google-calendar`. Extras use a hyphen, modules use an underscore: `google_calendar`.
- Reading `.env` to see which keys are set. Ask, or check that a name is set without printing its value.

## Docs

https://docs.shipvoice.dev/llms.txt lists every page. Add `.md` to a page's address to read it as Markdown. Source: https://github.com/shipvoicekit/shipvoice
