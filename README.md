# ShipVoice plugins

The plugins ShipVoice runs, and the SDK to build one. MIT.

A plugin gives a ShipVoice agent one more vendor or capability: a speech or model provider, a memory service, a knowledge store, noise cancellation. ShipVoice finds it by its entry point in the `shipvoice.plugins` group, named `<slot>.<id>`, and never imports a plugin it was not configured to use.

```
shipvoice-sdk/                 the contract, a fake host for tests, 'check' and 'new'
shipvoice-sdk-ui/              npm @shipvoice/sdk-ui: an integration's console page
plugins/providers/             speech-to-text, text-to-speech, LLM and realtime vendors
plugins/memory/                long-term memory: mem0, zep, graphiti
plugins/knowledge/             document search: pgvector, qdrant
plugins/enhancer/              noise cancellation on LiveKit Cloud
integrations/                  vendors a client connects in the console: bigin
```

Each plugin's code sits under its group, so an import reads the same as the folders:

```python
from shipvoice_plugins.memory import mem0
from shipvoice_plugins.providers import deepgram
```

ShipVoice itself never imports a plugin by name: it finds `memory.mem0` by its entry point, and an agent's config picks it by id.

Every plugin depends on `shipvoice-sdk` alone, on its contract line (for example >=0.1.0,<0.2), and exactly on its vendor's own library. None imports ShipVoice.

## Build a plugin

```bash
uv sync --package shipvoice-sdk
uv run shipvoice-sdk new provider acme
uv sync --package shipvoice-sdk --package shipvoice-plugins-acme
uv run shipvoice-sdk check shipvoice-plugins-acme
uv run --with pytest==9.1.1 pytest plugins/providers/shipvoice-plugins-acme/tests
```

`check` answers one question: will ShipVoice load this package? It checks the entry point's name, that the object loads and fits its slot's Protocol, that it calls itself by the same slot and id, that its credentials are environment variable names, and that it pins this SDK's contract.

## The contract version

The SDK carries `CONTRACT_VERSION`, now `0.1`. ShipVoice refuses at boot a plugin built on another contract line, and says which release of the plugin it needs. See [shipvoice-sdk/README.md](shipvoice-sdk/README.md).
