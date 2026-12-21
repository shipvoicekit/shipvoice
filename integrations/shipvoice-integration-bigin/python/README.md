# shipvoice-integration-bigin

Bigin by Zoho for ShipVoice. Once a client connects it:

- every call is kept on the caller's contact in Bigin, as a Call record and a Note;
- the agent knows a caller's name, email and company before it speaks;
- team pipelines and deals stay in step both ways with ShipVoice's boards;
- each new contact in Bigin with a number joins the campaign the client names.

## Connecting

Bigin signs in with a Zoho Self Client, made in the [Zoho API Console](https://api-console.zoho.com). The client gives:

- the data center, the end of the address they sign in at: `com`, `eu`, `in`, `com.au`, `jp` or `ca`;
- the Self Client's ID and secret;
- a code generated with the scopes ZohoBigin.modules.ALL, ZohoBigin.settings.ALL, ZohoBigin.notifications.ALL and ZohoSearch.securesearch.READ, or a refresh token made earlier. The code works once and lives 10 minutes. Connect swaps it for a refresh token, and only that is kept.

New-lead alerts need the install's public address, so Bigin can reach it.

## In a LiveKit agent or a Pipecat bot

```
pip install "shipvoice-integration-bigin[livekit]"   # or [pipecat]
```

```python
from shipvoice_sdk.livekit import tools          # or shipvoice_sdk.pipecat
from shipvoice_integrations.bigin import plugin

agent = Agent(instructions="...", tools=tools(plugin))
```

Set `SHIPVOICE_BIGIN_DATA_CENTER`, `SHIPVOICE_BIGIN_CLIENT_ID`, `SHIPVOICE_BIGIN_CLIENT_SECRET` and `SHIPVOICE_BIGIN_REFRESH_TOKEN`.

<details>
<summary>The tools</summary>

- `find_deal`: the caller's own deals, by the number they call from.
- `create_deal`: a new deal at the first stage of a pipeline.
- `move_deal`: one of their deals to another stage.
- `update_contact`: the name and email they gave, on their contact.
- `create_task`: a task for the team about them.

On a LiveKit phone call the caller's number comes from the SIP participant. Elsewhere pass it: `tools(plugin, call=lambda ctx: Call(caller="+14165550142"))`.

</details>

MIT.
