<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/components-dark.png">
    <img src="docs/assets/components.png" alt="What's inside shipvoice-plugins: providers, memory, knowledge, noise and integrations, built on shipvoice-sdk, between an agent's config and ShipVoice" width="100%">
  </picture>
</p>

<h3 align="center">Every vendor a ShipVoice agent can use, one package each.</h3>

<p align="center">
  <a href="https://pypi.org/project/shipvoice-sdk/"><img src="https://img.shields.io/pypi/v/shipvoice-sdk?style=flat-square&labelColor=0d1117&color=79c0ff&label=shipvoice-sdk" alt="shipvoice-sdk on PyPI"></a>
  <a href="https://www.npmjs.com/package/@shipvoice/sdk-ui"><img src="https://img.shields.io/npm/v/@shipvoice/sdk-ui?style=flat-square&labelColor=0d1117&color=d2a8ff&label=%40shipvoice%2Fsdk-ui" alt="@shipvoice/sdk-ui on npm"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-79c0ff?style=flat-square&labelColor=0d1117" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/contract-0.2-7ee787?style=flat-square&labelColor=0d1117" alt="Plugin contract 0.2">
  <img src="https://img.shields.io/badge/license-MIT-f2cc60?style=flat-square&labelColor=0d1117" alt="MIT license">
</p>

A ShipVoice agent is a JSON config. Each vendor it names, a speech model, a memory service, a
knowledge store, a CRM, is a **plugin**: one Python package with one entry point. ShipVoice finds
a plugin by that entry point, `<slot>.<id>`, and never imports one an agent did not name. This
repository holds every plugin ShipVoice ships, and the SDK to build your own.

## In your own LiveKit agent or Pipecat bot

An integration gives any agent its tools, with no ShipVoice: one line in the agent you already have.

```sh
pip install "shipvoice[calcom,livekit]"   # or [calcom,pipecat]
```

```python
from shipvoice.integrations.calcom import plugin
from shipvoice.sdk.livekit import tools  # or shipvoice.sdk.pipecat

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
| [`shipvoice-sdk/`](shipvoice-sdk) | The contract a plugin fits, a fake host to test it on, and two commands: `new` and `check`. |
| [`shipvoice-sdk-ui/`](shipvoice-sdk-ui) | npm `@shipvoice/sdk-ui`: hooks and components for an integration's own page in the console. |
| [`plugins/providers/`](plugins/providers) | Speech-to-text, LLM, text-to-speech and realtime vendors, one package over LiveKit's own plugins. |
| [`plugins/memory/`](plugins/memory) | Long-term caller memory. |
| [`plugins/knowledge/`](plugins/knowledge) | Document search for an agent's knowledge. |
| [`plugins/enhancer/`](plugins/enhancer) | Noise cancellation on LiveKit Cloud. |
| [`integrations/`](integrations) | Vendors a client connects in the console. |

## Plugins

### Providers

Every provider is in one package, [`shipvoice-plugins-providers`](plugins/providers/shipvoice-plugins-providers), and runs on LiveKit's own plugin for that vendor. Install the extra for each one you use, or `all`:

```sh
pip install "shipvoice-plugins-providers[deepgram,openai,cartesia]"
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
| [Mem0](plugins/memory/shipvoice-plugins-mem0) | Memory | Long-term caller memory in Mem0 | `memory.mem0` |
| [Zep](plugins/memory/shipvoice-plugins-zep) | Memory | Long-term caller memory in Zep | `memory.zep` |
| [Graphiti](plugins/memory/shipvoice-plugins-graphiti) | Memory | Long-term caller memory in a Graphiti graph | `memory.graphiti` |
| [pgvector](plugins/knowledge/shipvoice-plugins-pgvector) | Knowledge | The worker's own knowledge store in Postgres | `knowledge.pgvector` |
| [Qdrant](plugins/knowledge/shipvoice-plugins-qdrant) | Knowledge | The worker's own knowledge store in Qdrant | `knowledge.qdrant` |
| [Noise](plugins/enhancer/shipvoice-plugins-noise) | Noise | Noise cancellation on LiveKit Cloud, Krisp or ai-coustics | `enhancer.managed` |
| [Attio](integrations/shipvoice-integration-attio/python) | Integration | Attio, the CRM a client connects in the console | `integration.attio` |
| [Instantly](integrations/shipvoice-integration-instantly/python) | Integration | Instantly, the cold-email workspace a client connects in the console | `integration.instantly` |
| [Treg](integrations/shipvoice-integration-treg/python) | Integration | Treg, the marketplace of paid data and tool APIs a client connects in the console | `integration.treg` |
| [Meta Lead Ads](integrations/shipvoice-integration-meta-leads/python) | Integration | Each new lead from a client's Facebook and Instagram lead forms, read about once a minute | `integration.meta_leads` |
| [Notion](integrations/shipvoice-integration-notion/python) | Integration | The pages and databases a client picks, read and written through Notion's own MCP server | `integration.notion` |
| [Cal.com](integrations/shipvoice-integration-calcom/python) | Integration | An agent offers open times and books, moves and cancels the caller's booking in the client's own Cal.com | `integration.calcom` |
| [Photon](integrations/shipvoice-integration-photon/python) | Integration | Agents answer iMessage, SMS, WhatsApp, Telegram and email from the client's own Photon | `integration.photon` |
| [Google Calendar](integrations/shipvoice-integration-google-calendar/python) | Integration | Each person's own calendar, and the calendar agents book callers in | `integration.google_calendar` |
| [Setmore](integrations/shipvoice-integration-setmore/python) | Integration | Agents book the caller's appointment; each staff member's calendar shows on the team's | `integration.setmore` |
| [Gmail](integrations/shipvoice-integration-gmail/python) | Integration | Each person's mailbox, read and filed on contacts, and mail sent from it | `integration.gmail` |
| [Slack](integrations/shipvoice-integration-slack/python) | Integration | A team hears its alerts in a Slack channel | `integration.slack` |
| [Microsoft Teams](integrations/shipvoice-integration-teams/python) | Integration | A team hears its alerts in a Teams channel | `integration.teams` |
| [Discord](integrations/shipvoice-integration-discord/python) | Integration | A team hears its alerts in a Discord channel | `integration.discord` |
| [GitHub](integrations/shipvoice-integration-github/python) | Integration | A repository's published releases, posted by webhook | `integration.github` |
| [Twilio](integrations/shipvoice-integration-twilio/python) | Integration | The carrier behind a client's numbers, on its own Twilio account | `integration.twilio` |
| [X](integrations/shipvoice-integration-x/python) | Integration | A client's X account posts, replies and answers direct messages | `integration.x` |
| [Bigin](integrations/shipvoice-integration-bigin/python) | Integration | Bigin by Zoho, the CRM a client connects in the console | `integration.bigin` |

Memory, knowledge and noise plugins are a package each, named `shipvoice-plugins-<id>` (an integration:
`shipvoice-integration-<id>`). Every import reads the same as its folder:

```python
from shipvoice.plugins.memory import mem0
from shipvoice.plugins.providers import deepgram
```

## Use a plugin

The ready-made ShipVoice image carries every plugin here. On a source build, add one by id:

```sh
uv run shipvoice plugins add mem0
```

Then name it in an agent's config. To change vendors, change that one line.

## Build a plugin

```sh
uv sync --package shipvoice-sdk
uv run shipvoice-sdk new provider acme
uv sync --package shipvoice-sdk --package shipvoice-plugins-acme
uv run shipvoice-sdk check shipvoice-plugins-acme
uv run --with pytest==9.1.1 pytest plugins/providers/shipvoice-plugins-acme/tests
```

`new` writes a package that installs, loads and passes its own test. `check` answers one
question: will ShipVoice load this package? It checks the entry point's name, that the object
loads and fits its slot's Protocol, that it calls itself by the same slot and id, that its
credentials are environment variable names, and that it pins this SDK's contract.

Every plugin depends on `shipvoice-sdk` alone, on its contract line (for example
`>=0.1.0,<0.2`), and exactly on its vendor's own library. None imports ShipVoice.

## The contract version

The SDK carries `CONTRACT_VERSION`, now `0.2`. ShipVoice refuses at boot a plugin built on
another contract line, and says which release of the plugin it needs. See
[shipvoice-sdk/README.md](shipvoice-sdk/README.md).

## License

[MIT](LICENSE).
