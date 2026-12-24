<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/shipvoicekit/shipvoice/main/docs/assets/components-dark.png">
    <img src="https://raw.githubusercontent.com/shipvoicekit/shipvoice/main/docs/assets/components.png" alt="What's inside shipvoice: models, memory, knowledge, noise and integrations, built on the SDK, between an agent's config and ShipVoice" width="100%">
  </picture>
</p>

<h3 align="center">Every vendor a ShipVoice agent can use, in one package.</h3>

<p align="center">
  <a href="https://pypi.org/project/shipvoice/"><img src="https://img.shields.io/pypi/v/shipvoice?style=flat-square&labelColor=0d1117&color=79c0ff&label=shipvoice" alt="shipvoice on PyPI"></a>
  <a href="https://www.npmjs.com/package/@shipvoice/sdk-ui"><img src="https://img.shields.io/npm/v/@shipvoice/sdk-ui?style=flat-square&labelColor=0d1117&color=d2a8ff&label=%40shipvoice%2Fsdk-ui" alt="@shipvoice/sdk-ui on npm"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-79c0ff?style=flat-square&labelColor=0d1117" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/contract-0.5-7ee787?style=flat-square&labelColor=0d1117" alt="Plugin contract 0.5">
  <img src="https://img.shields.io/badge/license-MIT-f2cc60?style=flat-square&labelColor=0d1117" alt="MIT license">
</p>

A ShipVoice agent is a JSON config. Each vendor it names, a speech model, a memory service, a
knowledge store, a CRM, is a **plugin** with one entry point. ShipVoice finds a plugin by that
entry point, `<slot>.<id>`, and never imports one an agent did not name. This repository is one
Python package, `shipvoice`: every plugin ShipVoice ships, every model, and the SDK to build your
own. Each plugin's own libraries come with its extra:

```sh
pip install "shipvoice[calcom,slack,mem0,deepgram,livekit]"
```

Every plugin and model vendor has an extra named after it, even when it needs nothing more, plus
`livekit` (LiveKit Agents), `serve` (the standalone host), `plugins` (every plugin), `models`
(every model vendor), one per Any SFU transport (`cloudflare`, `daily`), `anysfu` (both),
`registers` and `all`.
A plugin or transport used without its extra says which one to install.

## In your own LiveKit agent

An integration gives any agent its tools, with no ShipVoice: one line in the agent you already have.

```sh
pip install "shipvoice[calcom,livekit]"
```

```python
from shipvoice.plugins.calcom import plugin
from shipvoice.sdk.livekit import tools

agent = Agent(instructions="...", tools=tools(plugin, zone="America/Toronto"))
```

The keys come from the environment, `SHIPVOICE_<ID>_<FIELD>`, or as a second argument. The tools say what they did in the words ShipVoice's own agents hear.

| Integration | Tools |
| --- | --- |
| Cal.com, Setmore, Google Calendar | `list_people`, `find_free_slots`, `book_appointment`, `find_appointment`, `move_appointment`, `cancel_appointment` |
| Bigin, Attio | `find_deal`, `create_deal`, `move_deal`, `update_contact`, and on Bigin `create_task` |
| Photon | `send_message`, `get_recent_messages`, `check_message` |
| Slack, Teams, Discord | `take_message` |
| Twilio | `send_sms`, `get_message_status` |
| Gmail | `send_email` |

## Any SFU

Cloudflare Realtime SFU and Daily are other companies' services. Any SFU connects a LiveKit
agent to them: a transport carries the agent's calls over that SFU. The agent's code stays as
it is; only how it starts changes.

```sh
pip install "shipvoice[cloudflare]"
```

```python
from shipvoice.anysfu.transports import cloudflare

# Your AgentServer, as it is today.

if __name__ == "__main__":
    cloudflare.run_app(server)
```

| Transport | Extra | Keys | Example |
| --- | --- | --- | --- |
| Cloudflare Realtime SFU | `cloudflare` | `CF_APP_ID`, `CF_APP_SECRET` | [`examples/anysfu/cloudflare`](https://github.com/shipvoicekit/shipvoice/tree/main/examples/anysfu/cloudflare) |
| Daily | `daily` | `DAILY_API_KEY` | [`examples/anysfu/daily`](https://github.com/shipvoicekit/shipvoice/tree/main/examples/anysfu/daily) |

Each serves browser calls and answers phone calls. Cloudflare runs over WebSockets by default;
its WebRTC mode, `CF_TRANSPORT=webrtc`, needs Python 3.12 or newer. To run several servers behind one address, see
[`examples/anysfu/many-servers`](https://github.com/shipvoicekit/shipvoice/tree/main/examples/anysfu/many-servers).

## Registers

A LiveKit LLM that speaks one way to a first-time caller and another to a regular, and
changes register for the topic and the moment: an upset, confused or hurried caller. Change
one argument of a normal LiveKit agent:

```sh
pip install "shipvoice[registers]"
```

```python
from shipvoice.registers import Register

session = AgentSession(
    stt="deepgram/nova-3", llm=Register("openai/gpt-4.1-mini"), tts="cartesia/sonic-3"
)
```

`Register` wraps a LiveKit Inference model string or any LiveKit LLM, and starts with a small
set of neutral rules. Your own rules are plain sentences:

```python
from shipvoice.registers import Moment, Register, Topic

llm = Register(
    "openai/gpt-4.1-mini",
    caller="returning",
    callers={"first_time": "Say who you are.", "returning": "Skip the introduction."},
    topics=[Topic(id="billing", name="a bill", sounds="Calm and exact.")],
    moments=[
        Moment(id="upset", sounds="Slow down. Say what went wrong."),
        Moment(
            id="price_objection",
            sounds="Acknowledge it, then show the value.",
            phrases=["too expensive"],
            ask="The caller pushes back on price.",
        ),
    ],
)
```

Limits: it works with STT, LLM and TTS pipelines; a speech-to-speech model gets only the
written rules, with `written_rules(...)` in its instructions. The English phrases miss most
upset callers, so a decision model (`decision_model=`) is recommended. An agent with its own
`llm=` needs that one wrapped too. See
[`examples/registers`](https://github.com/shipvoicekit/shipvoice/tree/main/examples/registers).

## What's inside

| Folder | What it holds |
| --- | --- |
| [`src/shipvoice/sdk/`](https://github.com/shipvoicekit/shipvoice/tree/main/src/shipvoice/sdk) | The contract a plugin fits, a fake host to test it on, and two commands: `new` and `check`. |
| [`src/shipvoice/plugins/`](https://github.com/shipvoicekit/shipvoice/tree/main/src/shipvoice/plugins) | Integrations, memory, knowledge and noise, one folder each. |
| [`src/shipvoice/models/`](https://github.com/shipvoicekit/shipvoice/tree/main/src/shipvoice/models) | Speech-to-text, LLM, text-to-speech and realtime vendors, over LiveKit's own plugins. |
| [`src/shipvoice/anysfu/`](https://github.com/shipvoicekit/shipvoice/tree/main/src/shipvoice/anysfu) | Any SFU: the Cloudflare and Daily transports, one folder each, on a shared internal core. |
| [`src/shipvoice/registers/`](https://github.com/shipvoicekit/shipvoice/tree/main/src/shipvoice/registers) | `Register`, a LiveKit LLM that speaks in your register, and its engine. |
| [`tests/`](https://github.com/shipvoicekit/shipvoice/tree/main/tests) | The tests, in the same five folders. |
| [`docs/`](https://github.com/shipvoicekit/shipvoice/tree/main/docs) | One page per plugin, the models page and the SDK page. |
| [`shipvoice-sdk-ui/`](https://github.com/shipvoicekit/shipvoice/tree/main/shipvoice-sdk-ui) | npm `@shipvoice/sdk-ui`: hooks and components for an integration's own page in the console. |
| [`integrations/`](https://github.com/shipvoicekit/shipvoice/tree/main/integrations) | The npm console pages of four integrations, each its own package. |
| [`pro/`](https://github.com/shipvoicekit/shipvoice/tree/main/pro) | The versions each ShipVoice Pro release runs, read by `shipvoice-sdk check --pro`. |

## Plugins

### Providers

Every model runs on LiveKit's own plugin for that vendor ([docs/models.md](https://github.com/shipvoicekit/shipvoice/blob/main/docs/models.md)). Install the extra for each one you use, or `models` for all of them:

```sh
pip install "shipvoice[deepgram,openai,cartesia]"
```

| Provider | Speech to text | LLM | Text to speech | Realtime | Entry point |
| --- | :---: | :---: | :---: | :---: | --- |
| Anthropic |  | ✓ |  |  | `provider.anthropic` |
| AssemblyAI | ✓ |  |  |  | `provider.assemblyai` |
| AsyncAI |  |  | ✓ |  | `provider.asyncai` |
| Baseten | ✓ | ✓ | ✓ |  | `provider.baseten` |
| Camb.ai |  |  | ✓ |  | `provider.cambai` |
| Cartesia | ✓ |  | ✓ |  | `provider.cartesia` |
| Cerebras |  | ✓ |  |  | `provider.cerebras` |
| Deepgram | ✓ |  | ✓ |  | `provider.deepgram` |
| ElevenLabs | ✓ |  | ✓ |  | `provider.elevenlabs` |
| Fish Audio | ✓ |  | ✓ | ✓ | `provider.fishaudio` |
| Gladia | ✓ |  |  |  | `provider.gladia` |
| Gnani |  |  | ✓ |  | `provider.gnani` |
| Google Cloud | ✓ |  | ✓ |  | `provider.google-cloud` |
| Google Gemini |  | ✓ | ✓ | ✓ | `provider.google` |
| Groq | ✓ | ✓ | ✓ |  | `provider.groq` |
| Inworld | ✓ |  | ✓ |  | `provider.inworld` |
| LMNT |  |  | ✓ |  | `provider.lmnt` |
| Meta | ✓ |  |  | ✓ | `provider.meta` |
| MiniMax |  |  | ✓ |  | `provider.minimax` |
| Mistral AI | ✓ | ✓ | ✓ |  | `provider.mistralai` |
| Murf |  |  | ✓ |  | `provider.murf` |
| OpenAI | ✓ | ✓ | ✓ | ✓ | `provider.openai` |
| Perplexity |  | ✓ |  |  | `provider.perplexity` |
| Phonic |  |  |  | ✓ | `provider.phonic` |
| Resemble AI |  |  | ✓ |  | `provider.resemble` |
| Respeecher |  |  | ✓ |  | `provider.respeecher` |
| Rime |  |  | ✓ |  | `provider.rime` |
| Sarvam | ✓ | ✓ | ✓ |  | `provider.sarvam` |
| Simplismart | ✓ |  | ✓ |  | `provider.simplismart` |
| Smallest AI | ✓ |  | ✓ |  | `provider.smallestai` |
| Soniox | ✓ |  | ✓ |  | `provider.soniox` |
| Speechify |  |  | ✓ |  | `provider.speechify` |
| Telnyx |  | ✓ |  |  | `provider.telnyx` |
| Together AI |  | ✓ |  |  | `provider.together` |
| Ultravox |  |  |  | ✓ | `provider.ultravox` |
| xAI |  | ✓ |  | ✓ | `provider.xai` |

Two providers also fill the full duplex stage, 'duplex': OpenAI with GPT-Live, which hands its work to the agent to run on the agent's own LLM, and Google Gemini with Gemini Live Duplex, which calls tools itself.

### Memory, knowledge, noise and integrations

| Plugin | Slot | What it does | Entry point |
| --- | --- | --- | --- |
| [Mem0](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/mem0.md) | Memory | Long-term caller memory in Mem0 | `memory.mem0` |
| [Zep](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/zep.md) | Memory | Long-term caller memory in Zep | `memory.zep` |
| [pgvector](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/pgvector.md) | Knowledge | The worker's own knowledge store in Postgres | `knowledge.pgvector` |
| [Qdrant](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/qdrant.md) | Knowledge | The worker's own knowledge store in Qdrant | `knowledge.qdrant` |
| [Noise](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/noise.md) | Noise | Noise cancellation on LiveKit Cloud, Krisp or ai-coustics | `enhancer.managed` |
| [Attio](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/attio.md) | Integration | Attio, the CRM a client connects in the console | `integration.attio` |
| [Instantly](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/instantly.md) | Integration | Instantly, the cold-email workspace a client connects in the console | `integration.instantly` |
| [Treg](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/treg.md) | Integration | Treg, the marketplace of paid data and tool APIs a client connects in the console | `integration.treg` |
| [Meta Lead Ads](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/meta_leads.md) | Integration | Each new lead from a client's Facebook and Instagram lead forms, read about once a minute | `integration.meta_leads` |
| [Notion](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/notion.md) | Integration | The pages and databases a client picks, read and written through Notion's own MCP server | `integration.notion` |
| [Cal.com](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/calcom.md) | Integration | An agent offers open times and books, moves and cancels the caller's booking in the client's own Cal.com | `integration.calcom` |
| [Photon](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/photon.md) | Integration | Agents answer iMessage, SMS, WhatsApp, Telegram and email from the client's own Photon | `integration.photon` |
| [Google Calendar](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/google_calendar.md) | Integration | Each person's own calendar, and the calendar agents book callers in | `integration.google_calendar` |
| [Setmore](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/setmore.md) | Integration | Agents book the caller's appointment; each staff member's calendar shows on the team's | `integration.setmore` |
| [Gmail](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/gmail.md) | Integration | Each person's mailbox, read and filed on contacts, and mail sent from it | `integration.gmail` |
| [Slack](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/slack.md) | Integration | A team hears its alerts in a Slack channel | `integration.slack` |
| [Microsoft Teams](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/teams.md) | Integration | A team hears its alerts in a Teams channel | `integration.teams` |
| [Discord](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/discord.md) | Integration | A team hears its alerts in a Discord channel | `integration.discord` |
| [GitHub](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/github.md) | Integration | A repository's published releases, posted by webhook | `integration.github` |
| [Twilio](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/twilio.md) | Integration | The carrier behind a client's numbers, on its own Twilio account | `integration.twilio` |
| [X](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/x.md) | Integration | A client's X account posts, replies and answers direct messages | `integration.x` |
| [Bigin](https://github.com/shipvoicekit/shipvoice/blob/main/docs/plugins/bigin.md) | Integration | Bigin by Zoho, the CRM a client connects in the console | `integration.bigin` |

Every plugin imports from `shipvoice.plugins`, and the speech and language models from `shipvoice.models`:

```python
from shipvoice.plugins import mem0
from shipvoice.models import deepgram
```

## Use a plugin

The ready-made ShipVoice image carries every plugin here. On a source build, add one by id:

```sh
uv run shipvoice plugins add mem0
```

Then name it in an agent's config. To change vendors, change that one line.

## Build a plugin

A plugin of your own is a package of its own that requires `shipvoice`:

```sh
pip install shipvoice
shipvoice-sdk new provider acme
pip install -e plugins/providers/shipvoice-plugins-acme
shipvoice-sdk check shipvoice-plugins-acme
pytest plugins/providers/shipvoice-plugins-acme/tests
```

`new` writes a package that installs, loads and passes its own test. `check` answers one
question: will ShipVoice load this package? It checks the entry point's name, that the object
loads and fits its slot's Protocol, that it calls itself by the same slot and id, that its
credentials are environment variable names, and that it pins this SDK's contract.

A plugin of your own depends on `shipvoice` on its contract line (for example `>=0.5.0,<0.6`)
and on its vendor's own library. None imports ShipVoice Pro.

## The contract version

The SDK carries `CONTRACT_VERSION`, now `0.5`. ShipVoice refuses at boot a plugin built on
another contract line, and says which release of the plugin it needs. See
[docs/sdk.md](https://github.com/shipvoicekit/shipvoice/blob/main/docs/sdk.md).

## Develop

```sh
uv sync --all-extras
uv run --with pytest==9.1.1 --with pytest-asyncio==1.5.0 --with pytest-timeout==2.4.0 pytest
```

## License

[MIT](https://github.com/shipvoicekit/shipvoice/blob/main/LICENSE).
