# Cloudflare RealtimeKit meeting example (experimental)

A LiveKit Agents voice agent that joins a
[RealtimeKit](https://developers.cloudflare.com/realtime/realtimekit/) meeting and talks with
the people in it. All of the code is in [`agent.py`](agent.py).

## Run

You need Node.js 20 or newer, and Chrome.

```sh
cp .env.example .env              # fill in the keys
uv run agent.py meeting-setup     # once: installs Cloudflare's RealtimeKit SDK
uv run agent.py
```

Join the same meeting from your own app and say hello. The agent shows up in the meeting as
George (set with `agent_name`) with its own tile.

## Good to know

- The agent hears everyone as one voice, and your entrypoint runs once for the whole group.
  When everyone has left, that session ends and the agent waits for the next people.
- When a host mutes the agent, nobody hears it. When a host removes it, it stops.
- The agent joins with your app's `group_call_participant` preset. `RTK_PRESET` picks another:
  choose one without host powers, so the agent can't mute or remove people.
- `engine="node"` in `run_app` uses Node alone, with no browser and much less memory. It is
  newer, so try it on your own meetings first.
- This runs Cloudflare's own web SDK, unchanged. Cloudflare doesn't support or endorse using
  it this way.
