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
  <img src="https://img.shields.io/badge/contract-0.1-7ee787?style=flat-square&labelColor=0d1117" alt="Plugin contract 0.1">
  <img src="https://img.shields.io/badge/license-MIT-f2cc60?style=flat-square&labelColor=0d1117" alt="MIT license">
</p>

A ShipVoice agent is a JSON config. Each vendor it names, a speech model, a memory service, a
knowledge store, a CRM, is a **plugin**: one Python package with one entry point. ShipVoice finds
a plugin by that entry point, `<slot>.<id>`, and never imports one an agent did not name. This
repository holds every plugin ShipVoice ships, and the SDK to build your own.

## What's inside

| Folder | What it holds |
| --- | --- |
| [`shipvoice-sdk/`](shipvoice-sdk) | The contract a plugin fits, a fake host to test it on, and two commands: `new` and `check`. |
| [`shipvoice-sdk-ui/`](shipvoice-sdk-ui) | npm `@shipvoice/sdk-ui`: hooks and components for an integration's own page in the console. |
| [`plugins/providers/`](plugins/providers) | Speech-to-text, LLM, text-to-speech and realtime vendors. |
| [`plugins/memory/`](plugins/memory) | Long-term caller memory. |
| [`plugins/knowledge/`](plugins/knowledge) | Document search for an agent's knowledge. |
| [`plugins/enhancer/`](plugins/enhancer) | Noise cancellation on LiveKit Cloud. |
| [`integrations/`](integrations) | Vendors a client connects in the console. |

## Plugins

### Providers

| Plugin | Speech to text | LLM | Text to speech | Realtime | Entry point |
| --- | :---: | :---: | :---: | :---: | --- |
| [Anthropic](plugins/providers/shipvoice-plugins-anthropic) |  | ✓ |  |  | `provider.anthropic` |
| [AssemblyAI](plugins/providers/shipvoice-plugins-assemblyai) | ✓ |  |  |  | `provider.assemblyai` |
| [AsyncAI](plugins/providers/shipvoice-plugins-asyncai) |  |  | ✓ |  | `provider.asyncai` |
| [Baseten](plugins/providers/shipvoice-plugins-baseten) | ✓ | ✓ | ✓ |  | `provider.baseten` |
| [Camb.ai](plugins/providers/shipvoice-plugins-cambai) |  |  | ✓ |  | `provider.cambai` |
| [Cartesia](plugins/providers/shipvoice-plugins-cartesia) | ✓ |  | ✓ |  | `provider.cartesia` |
| [Cerebras](plugins/providers/shipvoice-plugins-cerebras) |  | ✓ |  |  | `provider.cerebras` |
| [Deepgram](plugins/providers/shipvoice-plugins-deepgram) | ✓ |  | ✓ |  | `provider.deepgram` |
| [ElevenLabs](plugins/providers/shipvoice-plugins-elevenlabs) | ✓ |  | ✓ |  | `provider.elevenlabs` |
| [Fish Audio](plugins/providers/shipvoice-plugins-fishaudio) |  |  | ✓ |  | `provider.fishaudio` |
| [Gladia](plugins/providers/shipvoice-plugins-gladia) | ✓ |  |  |  | `provider.gladia` |
| [Gnani](plugins/providers/shipvoice-plugins-gnani) |  |  | ✓ |  | `provider.gnani` |
| [Google Cloud](plugins/providers/shipvoice-plugins-google-cloud) | ✓ |  | ✓ |  | `provider.google-cloud` |
| [Google Gemini](plugins/providers/shipvoice-plugins-google) |  | ✓ | ✓ | ✓ | `provider.google` |
| [Groq](plugins/providers/shipvoice-plugins-groq) | ✓ | ✓ | ✓ |  | `provider.groq` |
| [Inworld](plugins/providers/shipvoice-plugins-inworld) | ✓ |  | ✓ |  | `provider.inworld` |
| [LMNT](plugins/providers/shipvoice-plugins-lmnt) |  |  | ✓ |  | `provider.lmnt` |
| [MiniMax](plugins/providers/shipvoice-plugins-minimax) |  |  | ✓ |  | `provider.minimax` |
| [Mistral AI](plugins/providers/shipvoice-plugins-mistralai) | ✓ | ✓ | ✓ |  | `provider.mistralai` |
| [Murf](plugins/providers/shipvoice-plugins-murf) |  |  | ✓ |  | `provider.murf` |
| [OpenAI](plugins/providers/shipvoice-plugins-openai) | ✓ | ✓ | ✓ | ✓ | `provider.openai` |
| [Perplexity](plugins/providers/shipvoice-plugins-perplexity) |  | ✓ |  |  | `provider.perplexity` |
| [Phonic](plugins/providers/shipvoice-plugins-phonic) |  |  |  | ✓ | `provider.phonic` |
| [Resemble AI](plugins/providers/shipvoice-plugins-resemble) |  |  | ✓ |  | `provider.resemble` |
| [Respeecher](plugins/providers/shipvoice-plugins-respeecher) |  |  | ✓ |  | `provider.respeecher` |
| [Rime](plugins/providers/shipvoice-plugins-rime) |  |  | ✓ |  | `provider.rime` |
| [Sarvam](plugins/providers/shipvoice-plugins-sarvam) | ✓ | ✓ | ✓ |  | `provider.sarvam` |
| [Simplismart](plugins/providers/shipvoice-plugins-simplismart) | ✓ |  | ✓ |  | `provider.simplismart` |
| [Smallest AI](plugins/providers/shipvoice-plugins-smallestai) | ✓ |  | ✓ |  | `provider.smallestai` |
| [Soniox](plugins/providers/shipvoice-plugins-soniox) | ✓ |  | ✓ |  | `provider.soniox` |
| [Speechify](plugins/providers/shipvoice-plugins-speechify) |  |  | ✓ |  | `provider.speechify` |
| [Telnyx](plugins/providers/shipvoice-plugins-telnyx) |  | ✓ |  |  | `provider.telnyx` |
| [Together AI](plugins/providers/shipvoice-plugins-together) |  | ✓ |  |  | `provider.together` |
| [Ultravox](plugins/providers/shipvoice-plugins-ultravox) |  |  |  | ✓ | `provider.ultravox` |
| [xAI](plugins/providers/shipvoice-plugins-xai) |  | ✓ |  | ✓ | `provider.xai` |

### Memory, knowledge, noise and integrations

| Plugin | Slot | What it does | Entry point |
| --- | --- | --- | --- |
| [Mem0](plugins/memory/shipvoice-plugins-mem0) | Memory | Long-term caller memory in Mem0 | `memory.mem0` |
| [Zep](plugins/memory/shipvoice-plugins-zep) | Memory | Long-term caller memory in Zep | `memory.zep` |
| [Graphiti](plugins/memory/shipvoice-plugins-graphiti) | Memory | Long-term caller memory in a Graphiti graph | `memory.graphiti` |
| [pgvector](plugins/knowledge/shipvoice-plugins-pgvector) | Knowledge | The worker's own knowledge store in Postgres | `knowledge.pgvector` |
| [Qdrant](plugins/knowledge/shipvoice-plugins-qdrant) | Knowledge | The worker's own knowledge store in Qdrant | `knowledge.qdrant` |
| [Noise](plugins/enhancer/shipvoice-plugins-noise) | Noise | Noise cancellation on LiveKit Cloud, Krisp or ai-coustics | `enhancer.managed` |
| [Bigin](integrations/shipvoice-integration-bigin/python) | Integration | Bigin by Zoho, the CRM a client connects in the console | `integration.bigin` |

Each package is named `shipvoice-plugins-<id>` (an integration: `shipvoice-integration-<id>`),
and its import reads the same as its folder:

```python
from shipvoice_plugins.memory import mem0
from shipvoice_plugins.providers import deepgram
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

The SDK carries `CONTRACT_VERSION`, now `0.1`. ShipVoice refuses at boot a plugin built on
another contract line, and says which release of the plugin it needs. See
[shipvoice-sdk/README.md](shipvoice-sdk/README.md).

## License

[MIT](LICENSE).
