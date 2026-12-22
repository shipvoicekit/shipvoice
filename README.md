<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/components-dark.png">
    <img src="docs/assets/components.png" alt="What's inside shipvoice: models, memory, knowledge, noise and integrations, built on the SDK, between an agent's config and ShipVoice" width="100%">
  </picture>
</p>

<h3 align="center">Every vendor a ShipVoice agent can use, in one package.</h3>

<p align="center">
  <a href="https://pypi.org/project/shipvoice/"><img src="https://img.shields.io/pypi/v/shipvoice?style=flat-square&labelColor=0d1117&color=79c0ff&label=shipvoice" alt="shipvoice on PyPI"></a>
  <a href="https://www.npmjs.com/package/@shipvoice/sdk-ui"><img src="https://img.shields.io/npm/v/@shipvoice/sdk-ui?style=flat-square&labelColor=0d1117&color=d2a8ff&label=%40shipvoice%2Fsdk-ui" alt="@shipvoice/sdk-ui on npm"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-79c0ff?style=flat-square&labelColor=0d1117" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/contract-0.2-7ee787?style=flat-square&labelColor=0d1117" alt="Plugin contract 0.2">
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
(every model vendor) and `all`. A plugin used without its extra says which one to install.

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

## What's inside

| Folder | What it holds |
| --- | --- |
| [`src/shipvoice/sdk/`](src/shipvoice/sdk) | The contract a plugin fits, a fake host to test it on, and two commands: `new` and `check`. |
| [`src/shipvoice/plugins/`](src/shipvoice/plugins) | Integrations, memory, knowledge and noise, one folder each. |
| [`src/shipvoice/models/`](src/shipvoice/models) | Speech-to-text, LLM, text-to-speech and realtime vendors, over LiveKit's own plugins. |
| [`tests/`](tests) | The tests, in the same three folders. |
| [`docs/`](docs) | One page per plugin, the models page and the SDK page. |
| [`shipvoice-sdk-ui/`](shipvoice-sdk-ui) | npm `@shipvoice/sdk-ui`: hooks and components for an integration's own page in the console. |
| [`integrations/`](integrations) | The npm console pages of four integrations, each its own package. |
| [`pro/`](pro) | The versions each ShipVoice Pro release runs, read by `shipvoice-sdk check --pro`. |

## Plugins

### Providers

Every model runs on LiveKit's own plugin for that vendor ([docs/models.md](docs/models.md)). Install the extra for each one you use, or `models` for all of them:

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
| [Mem0](docs/plugins/mem0.md) | Memory | Long-term caller memory in Mem0 | `memory.mem0` |
| [Zep](docs/plugins/zep.md) | Memory | Long-term caller memory in Zep | `memory.zep` |
| [Graphiti](docs/plugins/graphiti.md) | Memory | Long-term caller memory in a Graphiti graph | `memory.graphiti` |
| [pgvector](docs/plugins/pgvector.md) | Knowledge | The worker's own knowledge store in Postgres | `knowledge.pgvector` |
| [Qdrant](docs/plugins/qdrant.md) | Knowledge | The worker's own knowledge store in Qdrant | `knowledge.qdrant` |
| [Noise](docs/plugins/noise.md) | Noise | Noise cancellation on LiveKit Cloud, Krisp or ai-coustics | `enhancer.managed` |
| [Attio](docs/plugins/attio.md) | Integration | Attio, the CRM a client connects in the console | `integration.attio` |
| [Instantly](docs/plugins/instantly.md) | Integration | Instantly, the cold-email workspace a client connects in the console | `integration.instantly` |
| [Treg](docs/plugins/treg.md) | Integration | Treg, the marketplace of paid data and tool APIs a client connects in the console | `integration.treg` |
| [Meta Lead Ads](docs/plugins/meta_leads.md) | Integration | Each new lead from a client's Facebook and Instagram lead forms, read about once a minute | `integration.meta_leads` |
| [Notion](docs/plugins/notion.md) | Integration | The pages and databases a client picks, read and written through Notion's own MCP server | `integration.notion` |
| [Cal.com](docs/plugins/calcom.md) | Integration | An agent offers open times and books, moves and cancels the caller's booking in the client's own Cal.com | `integration.calcom` |
| [Photon](docs/plugins/photon.md) | Integration | Agents answer iMessage, SMS, WhatsApp, Telegram and email from the client's own Photon | `integration.photon` |
| [Google Calendar](docs/plugins/google_calendar.md) | Integration | Each person's own calendar, and the calendar agents book callers in | `integration.google_calendar` |
| [Setmore](docs/plugins/setmore.md) | Integration | Agents book the caller's appointment; each staff member's calendar shows on the team's | `integration.setmore` |
| [Gmail](docs/plugins/gmail.md) | Integration | Each person's mailbox, read and filed on contacts, and mail sent from it | `integration.gmail` |
| [Slack](docs/plugins/slack.md) | Integration | A team hears its alerts in a Slack channel | `integration.slack` |
| [Microsoft Teams](docs/plugins/teams.md) | Integration | A team hears its alerts in a Teams channel | `integration.teams` |
| [Discord](docs/plugins/discord.md) | Integration | A team hears its alerts in a Discord channel | `integration.discord` |
| [GitHub](docs/plugins/github.md) | Integration | A repository's published releases, posted by webhook | `integration.github` |
| [Twilio](docs/plugins/twilio.md) | Integration | The carrier behind a client's numbers, on its own Twilio account | `integration.twilio` |
| [X](docs/plugins/x.md) | Integration | A client's X account posts, replies and answers direct messages | `integration.x` |
| [Bigin](docs/plugins/bigin.md) | Integration | Bigin by Zoho, the CRM a client connects in the console | `integration.bigin` |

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

A plugin of your own depends on `shipvoice` on its contract line (for example `>=0.3.0,<0.4`)
and on its vendor's own library. None imports ShipVoice Pro.

## The contract version

The SDK carries `CONTRACT_VERSION`, now `0.3`. ShipVoice refuses at boot a plugin built on
another contract line, and says which release of the plugin it needs. See
[docs/sdk.md](docs/sdk.md).

## Develop

```sh
uv sync --all-extras
uv run --with pytest==9.1.1 pytest
```

## License

[MIT](LICENSE).
