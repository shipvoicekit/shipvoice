# shipvoice-sdk

The contract a ShipVoice plugin fits, a fake host to test it on, and two commands. MIT.

A plugin is one entry point in the `shipvoice.plugins` group, named `<slot>.<id>` (`provider.deepgram`, `memory.mem0`). It never inherits a class of ShipVoice's: it fits a Protocol in `shipvoice_sdk.contracts`, and a vendor behind a ShipVoice feature fits that feature's contract in `shipvoice_sdk.features`.

```bash
uv run shipvoice-sdk new provider acme     # a package that installs, loads and passes its test
uv run shipvoice-sdk check                 # every installed plugin, as ShipVoice will load it
```

In a plugin's tests:

```python
from shipvoice_sdk.testing import load, settings


def test_it_builds():
    memory = load("memory", "acme").build(settings(key="k"))
```

## The contract version

`shipvoice_sdk.CONTRACT_VERSION` is `0.1`. A plugin requires this SDK on its contract line, for example shipvoice-sdk>=0.1.0,<0.2, so an SDK patch reaches every plugin without a new release of each; everything else a plugin needs stays pinned exactly. ShipVoice refuses, at boot, a plugin built on another contract line, and says which release it needs. Before 1.0 a line is the minor (0.1, 0.2); from 1.0 it is the major.
