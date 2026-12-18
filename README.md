<p align="center">
  <img src="docs/assets/components.png" alt="What's inside shipvoice-plugins: providers, memory, knowledge, noise and integrations, built on shipvoice-sdk, between an agent's config and ShipVoice" width="100%">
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

| Slot | Plugins |
| --- | --- |
| Providers (35) | anthropic, assemblyai, asyncai, baseten, cambai, cartesia, cerebras, deepgram, elevenlabs, fishaudio, gladia, gnani, google, google-cloud, groq, inworld, lmnt, minimax, mistralai, murf, openai, perplexity, phonic, resemble, respeecher, rime, sarvam, simplismart, smallestai, soniox, speechify, telnyx, together, ultravox, xai |
| Memory | mem0, zep, graphiti |
| Knowledge | pgvector, qdrant |
| Noise | noise |
| Integrations | bigin |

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
