---
name: shipvoice-any-sfu
description: Run an existing LiveKit agent on Daily or Cloudflare with ShipVoice Any SFU, for browser or phone calls. Use when someone says "run my LiveKit agent on Cloudflare", "use Daily with LiveKit Agents", "answer my Twilio number through Daily", "make outgoing calls from my agent", or already uses one of them. Covers setup, browser calls, incoming and outgoing phone calls, and running it on a server. Not for agents that stay on LiveKit Cloud or their own LiveKit server (use LiveKit's own skills).
license: MIT
---

# Any SFU

## Goal

The person's LiveKit agent takes a real call through Daily or Cloudflare. The agent's code stays the same apart from one import and its last line.

## Before you start

Read `.agents/shipvoice.md` if it exists. If it doesn't, find the entrypoint yourself. Check:

- The agent uses `AgentServer` and `@server.rtc_session()`. An older `WorkerOptions` agent has to move first. LiveKit's docs show how.
- `livekit-agents` is 1.9.2 or newer, and below 1.10. Python is 3.11 or newer.
- What it uses that won't work here: LiveKit Cloud noise cancellation such as Krisp, data streams, RPC and egress. **Tell the person before you change anything.**

If LiveKit already does what they need, say so. This is for people who want Daily or Cloudflare.

## 1. Pick one

| | Daily | Cloudflare |
| - | - | - |
| Browser calls | Yes, no public address needed | Yes, needs https |
| Phone calls | Through Twilio | Through Twilio, or another provider for incoming. In beta |
| Transfer and hang up on incoming calls | Yes | Not yet |
| Camera, captions and chat | No, audio only | Yes |

Phone calls that must reach a person: pick Daily. Video: pick Cloudflare. Already pay for one: use that.

## 2. Install and change the last line

```bash
uv add "shipvoice[cloudflare]"
```

```diff
+from shipvoice.anysfu.transports import cloudflare
 ...
 if __name__ == "__main__":
-    cli.run_app(server)
+    cloudflare.run_app(server)
```

For Daily, use `shipvoice[daily]` and `daily` in the same places. Remove the `cli` import if nothing else uses it.

The `console` command goes away with `cli.run_app`. Test in the browser from now on.

## 3. Keys

The person types these into `.env`. Never print a value or ask for it in the chat.

- **Cloudflare:** `CF_APP_ID` and `CF_APP_SECRET`, from the dashboard under Realtime, Serverless SFU.
- **Daily:** `DAILY_API_KEY`, from the dashboard under Developers.

The agent's model keys stay as they are. If it uses LiveKit Inference, it still needs its `LIVEKIT_` keys for the models.

## 4. First call, in a browser

```bash
python agent.py
```

Open the link it prints and talk. Always do this before phone calls: it proves the keys and the models with nothing else in the way.

Cloudflare has to reach the machine over https. With `cloudflared` installed, a temporary tunnel starts by itself. Anyone with the link can talk to the agent and use up model credit, so stop it when you're done.

## 5. Phone calls, if they want them

Read the page for the direction and the service first:

- https://docs.shipvoice.dev/anysfu/daily/telephony.md and https://docs.shipvoice.dev/anysfu/daily/outgoing.md
- https://docs.shipvoice.dev/anysfu/cloudflare/telephony.md and https://docs.shipvoice.dev/anysfu/cloudflare/outgoing.md

**Incoming:**

1. Set `PUBLIC_URL` to an https address that stays the same. A quick tunnel changes on every start and breaks the number.
2. Run `python agent.py phone-setup` once. It creates what it needs in their account and writes to `.env`. Check first that git ignores `.env`.
3. It prints a voice URL. The person sets it on their Twilio number, with **HTTP POST**. This replaces what the number does now, so ask what is on it and write the old value down.
4. Start the agent and ask the person to call.

**Outgoing** also needs `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `TWILIO_PHONE_NUMBER`.

Before the first call, set who the agent may call, such as `+1`: `CF_PHONE_ALLOW` on Cloudflare, `DAILY_PHONE_ALLOW` on Daily. **Without it, the agent can call or transfer to any number in the world, at the person's cost.**

```bash
python agent.py dial +15555550142
```

This rings a real phone and costs money. **Get a clear yes for each number.** Calling people who didn't ask for it is against the law in many places. Say so if they plan a list.

## 6. On a server

Run `python agent.py start` as a normal service. It serves `/healthz`, `/readyz` and `/metrics`. Set `MAX_CALLS`, and give the service at least `DRAIN_TIMEOUT` seconds to stop, or a deploy cuts live calls. Several servers, load balancers and Kubernetes: https://docs.shipvoice.dev/anysfu/production.md

## 7. Save and report

Add the service, the variable names, the start command and the public address to `.agents/shipvoice.md`. Leave out phone numbers and the voice URL, because it holds a token. Tell the person which calls you tested, and which LiveKit features they gave up.

## When it doesn't work

| What you see | Look at |
| - | - |
| `missing CF_APP_ID, CF_APP_SECRET` or `DAILY_API_KEY is not set` | The env file isn't loaded before `run_app`. Call `load_dotenv()` at the top. |
| The page loads but nobody answers | The agent's own log. It is usually a model key. |
| Cloudflare browser call never connects | `PUBLIC_URL` isn't reachable over https, or a proxy blocks WebSockets on `/cf-adapter/`. |
| The number rings and drops | The voice URL is old, or set to GET. Run `phone-setup` again and compare. |
| The first call to a new Cloudflare SIP address fails | It needs about 90 seconds after it is made. |
| Every call after two hours fails on Daily | The room expired. Set `DAILY_ROOM_URL`, or restart the program when it exits. |

`python agent.py --help` lists every command and setting.
