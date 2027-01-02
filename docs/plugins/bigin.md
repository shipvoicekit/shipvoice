# bigin: `shipvoice[bigin]`

Bigin by Zoho for ShipVoice. Once a client connects it:

- every call is kept on the caller's contact in Bigin, as a Call record and a Note;
- the agent knows a caller's name, email and company before it speaks;
- team pipelines and deals stay in step both ways with ShipVoice's boards;
- each deal brings your own fields (up to 38), its tags and its tasks, read only.

A new account is only read. Turn on **Write to Bigin** in its settings when you are ready: until then calls, names, emails and cards stay in ShipVoice, and nothing in Bigin changes.

## Connecting

Bigin signs in with a Zoho Self Client, made in the [Zoho API Console](https://api-console.zoho.com). The client gives:

- the data center, the end of the address they sign in at: `com`, `eu`, `in`, `com.au`, `jp` or `ca`;
- the Self Client's ID and secret;
- a code generated with the scopes ZohoBigin.modules.ALL, ZohoBigin.settings.ALL and ZohoSearch.securesearch.READ, or a refresh token made earlier. The code works once and lives 10 minutes. Connect swaps it for a refresh token, and only that is kept.

## In a LiveKit agent

```
pip install "shipvoice[bigin,livekit]"
```

```python
from shipvoice.sdk.livekit import tools
from shipvoice.plugins.bigin import plugin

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
