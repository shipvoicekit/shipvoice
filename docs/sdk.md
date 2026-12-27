# The SDK: `shipvoice.sdk`

The contract a ShipVoice plugin fits, a fake host to test it on, and two commands. MIT.

A plugin is one entry point in the `shipvoice.plugins` group, named `<slot>.<id>` (`provider.deepgram`, `memory.mem0`). It never inherits a class of ShipVoice's: it fits a Protocol in `shipvoice.sdk.contracts`. A memory service subclasses `shipvoice.memory.Memory`, a vector database `shipvoice.vectordb.VectorDB`, and the enhancer and MCP vendors fit their contract in `shipvoice.sdk.features`.

```bash
uv run shipvoice-sdk new provider acme     # a package that installs, loads and passes its test
uv run shipvoice-sdk check                 # every installed plugin, as ShipVoice will load it
```

A community integration lives in a repository of its own and is added to ShipVoice Pro from its GitHub URL. It is installed beside Pro and held to the versions Pro runs, so check it fits first:

```bash
uv run shipvoice-sdk new integration acme              # a repository: package, test, MIT licence, CI
uv run shipvoice-sdk check shipvoice-integration-acme --pro latest
```

'--pro' reads Pro's pinned versions from 'pro/<version>/constraints.txt' in this repository ('latest', a version such as 0.37.12, or a local file). It fails on a requirement no version Pro runs meets, and on an id one of Pro's own plugins uses. The CI that 'new integration' writes runs it on every push.

In a plugin's tests:

```python
from shipvoice.sdk.testing import load, settings


def test_it_builds():
    memory = load("memory", "acme").build(settings(key="k"))
```

## Integrations

An integration is a vendor a client connects in the console: a CRM, a calendar, a lead source. It runs in the Control Plane, never in a call, and is one entry point in the same `shipvoice.plugins` group, named `integration.<id>`. Build it with `Integration(...)` from `shipvoice.sdk.plugins`:

- `fields` and `ways` are what the connect form asks for. `test(http, values)` returns an `Outcome`.
- `events` lists what it wants to hear (`call.ended`, `contact.changed`, `card.moved`), and `on(event, payload, ctx)` handles each one.
- `on_connect` and `on_disconnect` run when a connection is saved or removed, for example to start a vendor's push channel.
- `hooks` are webhooks under `/api/v1/hooks/<id>/`. Each hook's `key` says which connection a request is for, through a state lookup.
- `every` holds timers the host runs for each connection, such as renewing that channel.
- `routes` are the calls the integration's own console page makes.
- `tools` are things an agent or Hermes Agent can do. They run in the Control Plane with the connection's context.
- `crm` is the object behind the CRM capabilities it offers: `Crm`, `CrmPipelines`, `ContactSync`, `KeptNote` and `Watch`. `KeptNote` is one note on a contact that the host rewrites in place.

The `Context` holds one connection's values, an HTTP client, that connection's own `state`, and `host` actions such as adding leads to a campaign. It never holds the install's keys, another connection's values, or a database session. State is JSON per key with revisions. A plugin never ships a migration; it declares `state_version` and an `upgrade` instead.

`shipvoice.sdk.plugins.testing` has `context()`, which builds a fake host and state for an integration's tests, and `load_integration()`.

## Run an integration without ShipVoice

Every integration also runs on its own, in any FastAPI app. Its console page's routes and its tools are served from the environment's keys:

    pip install 'shipvoice[serve,instantly]'

    from fastapi import FastAPI
    from shipvoice.sdk.plugins.serve import router
    from shipvoice.plugins.instantly import plugin

    app = FastAPI()
    app.include_router(router(plugin), prefix="/instantly")

Set SHIPVOICE_INSTANTLY_API_KEY, one variable per field. 'GET /instantly/' lists its routes and tools; 'POST /instantly/tools/<id>' runs a tool; '/instantly/x/<path>' is what its React page calls. What needs ShipVoice itself (contacts, campaigns, the team) answers as an empty host would.

## The contract version

`shipvoice.sdk.CONTRACT_VERSION` is `0.5`. A plugin names the contract it was built on with the lower bound of its requirement, and stops at the next major: `shipvoice>=0.5.0,<1`. The package's releases move faster than the contract, so a new release reaches every plugin without a new release of each; everything else a plugin needs stays pinned exactly. ShipVoice refuses, at boot, a plugin built on another contract line, and says which release it needs. Before 1.0 a line is the minor (0.1, 0.2); from 1.0 it is the major.
