---
name: shipvoice-build-plugin
description: Build a ShipVoice plugin for a service that has none, so any LiveKit agent can use it. Use when someone says "there's no plugin for my CRM", "connect my agent to our own API", "write a ShipVoice plugin" or "make a community plugin". Covers picking the job, writing the calls, tests, the compatibility check and sharing it. Not for a plugin that already exists (use shipvoice-add-plugin) and not for a single tool in one agent (use LiveKit function tools).
license: MIT
---

# Build a plugin

## Goal

A small Python package that connects one service, passes its tests and ShipVoice's own check, and gives a LiveKit agent working tools. The person writes the calls to the service. ShipVoice supplies the tools, their wording and the limits per call.

## Is a plugin the right thing?

- One tool, one agent: a LiveKit function tool is simpler. https://docs.livekit.io/agents/logic/tools/definition/
- The service is in the list at https://docs.shipvoice.dev/llms.txt: use that plugin.
- Several agents, or something to share: build a plugin.

## 1. Pick the job

A plugin fills a job. The job decides which tools the agent gets.

| `Integration(...)` argument | Tools | Copy from |
| - | - | - |
| `booking` | find people and free slots, book, find, move, cancel | `plugins/calcom` |
| `crm` | find, create and move a deal, update a contact | `plugins/attio` |
| `chats` | send a message, read recent, check one | `plugins/photon` |
| `alerts` | take a message for the team | `plugins/slack` |
| `mail` | send an email | `plugins/gmail` |
| `carrier` | send a text, check its status | `plugins/twilio` |

The sources are in https://github.com/shipvoicekit/shipvoice/tree/main/src/shipvoice. Read the closest one before you write. The exact methods for each job are in `sdk/plugins/` there: `booking.py`, `crm.py`, `chats.py`, `alerts.py`, `mail.py` and `carriers.py`.

If no job fits, use LiveKit function tools. `Integration` also takes `tools=`, but those run only in ShipVoice Pro.

Then read the service's own API docs. Write down: how it signs in, the two or three calls you need, its limits, and whether it has a test account. Don't guess an endpoint.

## 2. Start it

You need uv. The id is lowercase letters, digits and underscores.

```bash
uvx --from shipvoice shipvoice-sdk new integration acme
cd shipvoice-integration-acme
```

**Fix the version range before anything else.** In `pyproject.toml`, set the shipvoice dependency to:

```toml
dependencies = ["shipvoice>=0.5.0,<1"]
```

Up to 0.19.1, the range the command writes doesn't install beside the current shipvoice, and the check in step 4 fails with "built on contract 0.6". Keep any other dependencies that are there. If the range already allows your installed version, leave it.

## 3. Write it

Everything goes in `shipvoice/plugins/acme/__init__.py`. Don't add an `__init__.py` to `shipvoice/` or `shipvoice/plugins/`: the folders are shared with the main package. A complete small plugin for `alerts`:

```python
from shipvoice.sdk.plugins import Integration, Outcome, Reached


class AcmeDesk:
    ways = ("webhook",)

    def refuses(self, way, secret):
        return None if secret.startswith("https://") else "Paste the webhook URL."

    async def check(self, client, way, secret):
        return Reached("Acme")

    async def destinations(self, client, way, secret):
        return []

    async def post(self, client, way, secret, destination, text):
        try:
            answer = await client.post(secret, json={"message": text}, timeout=10)
        except Exception as error:
            return f"Could not reach Acme ({type(error).__name__})"
        return None if answer.is_success else f"Acme answered {answer.status_code}"


DESK = AcmeDesk()


async def test(client, values):
    wrong = DESK.refuses("webhook", values.get("webhook", ""))
    return Outcome(wrong is None, wrong or "The webhook looks right.")


plugin = Integration(
    id="acme",
    name="Acme",
    category="Alerts",
    does="Callers' messages reach the team in Acme.",
    test=test,
    alerts=DESK,
)
```

Rules that matter on a live call:

- Use the `client` you are given. It is an `httpx.AsyncClient`. Never block with `requests`.
- Set a short timeout. The caller is waiting in silence.
- Return a plain reason when something fails. The agent says it to the caller, so never include a key, a URL or a raw error body.
- Never report success you didn't see. A timeout on a booking means "I'm not sure it went through".
- `test` must read, never write. If the service has a "who am I" call, use it, so a wrong key fails here and not on a call.

Keys come from the environment as `SHIPVOICE_ACME_<FIELD>`. The person sets the values. Tests use made-up ones.

## 4. Test and check

Write a test for the call that works, a refused key, a timeout and a server error. `httpx.MockTransport` gives you all four without the real service.

```python
import asyncio

import httpx
import pytest
from shipvoice.plugins.acme import DESK

URL = "https://acme.example/hook"


def post(answer):
    async def run():
        transport = httpx.MockTransport(answer)
        async with httpx.AsyncClient(transport=transport) as client:
            return await DESK.post(client, "webhook", URL, None, "Call John Doe back")

    return asyncio.run(run())


@pytest.mark.parametrize(
    ("status", "said"),
    [(200, None), (401, "Acme answered 401"), (500, "Acme answered 500")],
)
def test_it_says_what_happened(status, said):
    assert post(lambda request: httpx.Response(status)) == said


def test_a_slow_service_is_not_a_success():
    def slow(request):
        raise httpx.ReadTimeout("slow")

    assert post(slow) == "Could not reach Acme (ReadTimeout)"
```

```bash
uv sync
uv run pytest
uv run shipvoice-sdk check shipvoice-integration-acme
```

The last line must print `shipvoice-integration-acme: ok`. To use it in ShipVoice Pro as well, add `--pro latest`.

## 5. Use it in an agent

In the agent's project:

```bash
uv add --editable ../shipvoice-integration-acme
```

```python
from shipvoice.plugins.acme import plugin
from shipvoice.sdk.livekit import tools

agent = Agent(instructions="You help callers.", tools=tools(plugin))
```

Build the tools inside the entrypoint, once per call. Then try a real conversation with `python agent.py console --text`. **Ask before the first call that sends or changes something real.**

## 6. Share it, if they want to

The repository and the licence are theirs. Before it goes public, check that no key, customer name or internal address is in the code, the tests or the git history. Publishing to PyPI can't be undone, so the person does it or says yes to it.

## Save and report

Add the plugin's folder and variable names to the agent project's `.agents/shipvoice.md`. Tell the person what works, what was tested only against a fake service, and what the service itself doesn't allow.

Docs: https://docs.shipvoice.dev/build-your-own-plugin.md
