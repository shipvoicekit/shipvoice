# shipvoice

ShipVoice integrations and plugins for voice agents. Pick what you need as extras:

```
pip install "shipvoice[calcom,bigin,livekit]"
```

```python
from shipvoice.sdk.livekit import tools
from shipvoice.integrations.calcom import plugin

agent = Agent(instructions="You book appointments.", tools=tools(plugin))
```

Each extra is its own package (`shipvoice-integration-calcom`, `shipvoice-plugins-mem0` and so on), all under the one `shipvoice` import path. `livekit` and `pipecat` add the adapter for that framework.

MIT.
