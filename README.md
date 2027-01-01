<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/shipvoicekit/shipvoice/main/docs/assets/lockup-dark.svg">
    <img src="https://raw.githubusercontent.com/shipvoicekit/shipvoice/main/docs/assets/lockup-light.svg" alt="ShipVoice" width="360">
  </picture>
</p>

<h3 align="center">The hard parts of voice agents. Solved, and free.</h3>

<p align="center">
  <a href="https://pypi.org/project/shipvoice/"><img src="https://img.shields.io/pypi/v/shipvoice?style=flat-square&labelColor=0d1117&color=79c0ff&label=shipvoice" alt="shipvoice on PyPI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-79c0ff?style=flat-square&labelColor=0d1117" alt="Python 3.11+">
  <a href="https://github.com/shipvoicekit/shipvoice/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-f2cc60?style=flat-square&labelColor=0d1117" alt="MIT license"></a>
</p>


ShipVoice is the open source toolkit for [LiveKit](https://docs.livekit.io/agents/) voice agents. Your
agent can book in Cal.com, Google Calendar or Setmore, remember each caller, answer from your own
documents, update your CRM and hold callers in a queue. Every team rebuilds these pieces around the
model, so I build them once, in the open. You keep your own agent and add only the parts you need.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/shipvoicekit/shipvoice/main/docs/assets/overview-dark.png">
    <img src="https://raw.githubusercontent.com/shipvoicekit/shipvoice/main/docs/assets/overview-light.png" alt="The caller reaches a LiveKit agent over LiveKit or Any SFU. Inside: voice isolation, voice activity detection, speech to text by speaker, Register around the LLM, and text to speech. ShipVoice adds memory, knowledge, vector databases and plugins." width="100%">
  </picture>
</p>

## Contents

| | Part | What it does | Extra |
| --- | --- | --- | --- |
| **Hearing** | [Voice isolation](#voice-isolation) | Hears the caller, not the TV | `livekit-cloud` |
| | [Voice activity detection](#voice-activity-detection) | Knows when someone is speaking | `silero` |
| | [Speaker diarization](#speaker-diarization) | Knows who is speaking | `deepgram` |
| **Speaking** | [Registers](#registers) | Changes how the agent talks to each caller | `registers` |
| **Calls** | [Any SFU](#any-sfu) | Runs your agent on Cloudflare or Daily | `cloudflare`, `daily` |
| | [Call queue](#call-queue) | Holds callers when every agent is busy | `queue` |
| | [SIP line](#sip-line) | Answers and places calls on a SIP login (a PBX extension) with your agent | `sipline` |
| | [Autoscale](#autoscale) | Keeps empty workers ready so no caller waits for a cold start, decided in your backend | `autoscale` |
| **Knowing** | [Memory](#memory) | Remembers each caller between calls | `mem0`, `zep`, `memanto` |
| | [Knowledge](#knowledge) | Answers from your own documents | `notion`, `google-drive` |
| | [Learning](#learning) | Keeps what your agent could not answer, and gives it the answers you approve | `learning` |
| | [Vector databases](#vector-databases) | Stores and searches those documents | `qdrant`, `pgvector`, `pinecone`, `moss`, `weaviate`, `turbopuffer`, `zilliz`, `mongodb`, `elastic`, `redis`, `azure-search`, `vectorize` |
| **Keeping** | [Storage and cache](#storage-and-cache) | Keeps files in your bucket and answers in your cache | `s3`, `cache` |
| | [Transcript redaction](#transcript-redaction) | Masks SINs, cards, phones and names before a transcript is kept | `redact` |
| **Doing** | [Plugins](#plugins) | Books, texts, emails and updates your CRM | one per plugin |
| | [Build your own](#build-your-own-plugin) | Adds the service you use | |

Each part is an extra of one package, so you install only what you use:
`pip install "shipvoice[registers,calcom]"`.

## Hearing

A phone call is rarely one clean voice. These three run before your model reads a word, and a mistake
here reaches everything after it. They are LiveKit's own pieces. ShipVoice pins versions that work
together, and this is how I set them up.

### Voice isolation

Keeps the caller and removes other voices, not only noise. Phone audio needs its own model:

```sh
pip install "shipvoice[livekit,livekit-cloud]"
```

```python
from livekit import rtc
from livekit.agents import room_io
from livekit.plugins import noise_cancellation


def isolate(params):
    phone = params.participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
    return noise_cancellation.BVCTelephony() if phone else noise_cancellation.BVC()


room_options = room_io.RoomOptions(
    audio_input=room_io.AudioInputOptions(noise_cancellation=isolate),
)
```

Pass `room_options` to `session.start()`. It needs LiveKit Cloud, so it does not run on Any SFU.
[Read about voice isolation](https://docs.shipvoice.dev/isolation/livekit-cloud).

### Voice activity detection

Decides when speech starts and stops. Too eager, and a cough interrupts your agent. Too slow, and every
reply comes late. Raise the threshold on a noisy line:

```sh
pip install "shipvoice[livekit,silero]"
```

```python
from livekit.plugins import silero

session = AgentSession(
    vad=silero.VAD.load(activation_threshold=0.6, min_silence_duration=0.4),
    ...
)
```

### Speaker diarization

Tells voices apart on one line, so the agent answers the caller and not the person beside them. The
speech to text labels each speaker, and the adapter follows the main one, judged by loudness over time:

```sh
pip install "shipvoice[livekit,deepgram]"
```

```python
from livekit.agents.stt import MultiSpeakerAdapter
from livekit.plugins import deepgram

session = AgentSession(
    stt=MultiSpeakerAdapter(
        stt=deepgram.STT(model="nova-3", enable_diarization=True),
        suppress_background_speaker=True,
    ),
    ...
)
```

Leave `suppress_background_speaker` out when two people share the phone and both should be heard.

## Registers

Speak one way to a first-time caller and another to a regular, and change when someone is upset,
confused or in a hurry. You wrap your agent's LLM:

```sh
pip install "shipvoice[registers]"
```

```python
from shipvoice.registers import Register

session = AgentSession(
    stt="deepgram/nova-3",
    llm=Register("openai/gpt-4.1-mini"),
    tts="cartesia/sonic-3",
)
```

It starts with a small set of neutral rules, and your own rules are plain sentences. Your code can act
on a moment too: `register.on_moment("wants_person", callback)`. It works with
STT, LLM and TTS pipelines. [Read about registers](https://docs.shipvoice.dev/registers).

## Any SFU

Run the same LiveKit agent over Cloudflare Realtime SFU or Daily, for browser calls and phone calls.
Only its last line changes:

```sh
pip install "shipvoice[cloudflare]"
```

```python
from shipvoice.anysfu.transports import cloudflare

if __name__ == "__main__":
    cloudflare.run_app(server)  # your AgentServer, as it is today
```

| | Browser calls | Phone calls | Example |
| --- | --- | --- | --- |
| Cloudflare | [Guide](https://docs.shipvoice.dev/anysfu/cloudflare/web-browser) | [Guide](https://docs.shipvoice.dev/anysfu/cloudflare/telephony) | [Code](https://github.com/shipvoicekit/shipvoice/tree/main/examples/anysfu/cloudflare) |
| Daily | [Guide](https://docs.shipvoice.dev/anysfu/daily/web-browser) | [Guide](https://docs.shipvoice.dev/anysfu/daily/telephony) | [Code](https://github.com/shipvoicekit/shipvoice/tree/main/examples/anysfu/daily) |

On Cloudflare the agent can also see the caller's camera or screen, send live captions and take
typed chat: see [video, captions and chat](https://github.com/shipvoicekit/shipvoice/tree/main/examples/anysfu/cloudflare#video-captions-and-chat).
It can join a RealtimeKit meeting too, which is experimental: see the
[meeting example](https://github.com/shipvoicekit/shipvoice/tree/main/examples/anysfu/cloudflare-meeting).

Going live? Read [Any SFU in production](https://docs.shipvoice.dev/anysfu/production).

## Call queue

Your agent takes so many calls at once. The next caller hears hold music and "You are number 1 in line",
and gets through when a call ends. Your backend decides; your agent only holds the caller.

```sh
pip install "shipvoice[queue]"
```

In your FastAPI backend, beside your own lifespan (or on its own: `shipvoice-sdk queue serve front-desk --seats 8`):

```python
from shipvoice.queue import Queue

queue = Queue("front-desk", seats=8)
app.include_router(queue.router(), prefix="/queue-api")
```

In your agent, with `SHIPVOICE_QUEUE_API` and `SHIPVOICE_QUEUE_TOKEN` set:

```python
from shipvoice.queue import QueueTask


class FrontDesk(Agent):
    async def on_enter(self):
        if await QueueTask("front-desk"):
            await self.session.generate_reply(instructions="Greet the caller.")
```

- **On hold**, no speech to text and no LLM runs. If the caller hangs up, `QueueTask` gives `False`.
- **A crash** frees its seat about ten seconds later, and a job that restarts keeps its place.
- **Several workers and servers** share one line when `SHIPVOICE_QUEUE_DB` is a `postgresql://` address.
  Without it, the line is a SQLite file on one machine.
- **Callbacks**: after `offer_callback_after` seconds a caller can press 1 and hang up, and keeps their
  place. The backend rings them back through your LiveKit outbound trunk when a seat frees. Set
  `SHIPVOICE_QUEUE_SIP_TRUNK` and `SHIPVOICE_QUEUE_AGENT`; without them, no one is offered a callback.
  A callback nobody answers rings again `callback_retry_after` seconds later (10 minutes), up to
  `callback_tries` times. A voicemail that answers counts as answered: the queue does not detect one.
- **The callback number**: pressing 1 books the caller ID at once, then the caller confirms it or
  presses 2 and keys in another. One callback per number. `blocked_numbers=["+18005550100", "+1900*"]`
  are never rung, such as your own lines, and only `callback_countries` (North America by default)
  are, so a keyed "00882..." is refused.
- **Opening hours**: `Queue(..., hours=Hours.weekdays("09:00", "17:00", timezone="America/Toronto",
  closed=["2026-12-25"]))`. Outside them a caller hears that you are closed and when you open, and can
  press 1 for a callback that rings once you do. Callers already waiting at closing time are still served.
- **Seats, hours and blocked numbers change while it runs**: `PATCH /queue/rules` with `{"seats": 12}`,
  `{"hours": {"timezone": "America/Toronto", "weekly": {"mon": [["09:00", "17:00"]]}}}` or
  `{"hours": null}`. The rules are stored, so a restart or a new worker keeps what PATCH changed.
- **Webhooks** tell your systems who waits, who got through, who left, who called while closed
  (`call.closed`), and each callback: booked, changed, dialed, missed. Set `SHIPVOICE_QUEUE_WEBHOOK_URL` and `SHIPVOICE_QUEUE_WEBHOOK_SECRET` where the backend runs.

A held call has been answered, so your phone company bills it. Cap the line with `max_waiting`.
Ended calls, callbacks and sent webhooks are deleted after `keep_for` seconds (a week).

To watch it live, draw `GET /queue` with the
React blocks in [`@shipvoice/queue-ui`](https://github.com/shipvoicekit/shipvoice/tree/main/shipvoice-queue-ui):

<p align="center">
  <img src="https://raw.githubusercontent.com/shipvoicekit/shipvoice/main/docs/assets/queue.png" alt="The queue page with sample calls: seats in use and callers waiting over the last hour, each caller as a figure, the waiting list, and the team." width="80%">
</p>

[Try the agent](https://github.com/shipvoicekit/shipvoice/blob/main/examples/queue/agent.py) and
[the backend](https://github.com/shipvoicekit/shipvoice/blob/main/examples/queue/backend.py).

## SIP line

Some phone lines come as a username and password, not a trunk: a hosted PBX extension, a Twilio
SIP domain user. LiveKit cannot sign in to a line like that. Your FastAPI app signs the line in and
passes each call between the line and LiveKit, in both directions. Your agent stays as it is.

```sh
pip install "shipvoice[sipline]"
```

```python
from shipvoice.sipline import router

app.include_router(router(), prefix="/lines")  # reads SIPLINE_* from the environment
```

```python
from shipvoice.sipline import outbound_trunk

# in your agent: place an outgoing call through the line
await lk.sip.create_sip_participant(
    api.CreateSIPParticipantRequest(
        sip_trunk_id=await outbound_trunk(), sip_call_to=number, room_name=room
    )
)
```

- **Audio** goes directly between the phone company and LiveKit. The app relays only the call setup.
- **On LiveKit** there is nothing to set up by hand: with your LiveKit keys and your agent's name, the app makes the
  inbound trunk, the dispatch rule and the outbound trunk, and reuses them on every start.
- **A redeploy** hands the line to the new copy, and calls in progress keep their audio and their hang-up.
- **A person's phone** on the same line is never signed out.

Tested live on two providers. [Read the setup and the limits](https://github.com/shipvoicekit/shipvoice/blob/main/docs/sipline.md)
and [try the example](https://github.com/shipvoicekit/shipvoice/tree/main/examples/sipline).

## Autoscale

Each worker takes a fixed number of calls and says no to the next, which LiveKit gives to
another worker at once. A seat frees the moment the caller hangs up. Your backend keeps enough
empty seats for the calls that arrive while a new worker boots, starts workers on Modal or
Cloudflare, and stops only workers with no call.

```sh
pip install "shipvoice[autoscale]"
```

```python
from shipvoice import autoscale

# on the worker
autoscale.enable(server, seats=4)

# in your backend
app.include_router(autoscale.Autoscale("front-desk").router(), prefix="/autoscale")
```

[Read about autoscale](https://docs.shipvoice.dev/autoscale).

## Memory

Your agent remembers each caller between calls: they prefer mornings, they're waiting on a quote. Swap
LiveKit's `Agent` for `Mem0Agent`, `ZepAgent` or `MemantoAgent`:

```sh
pip install "shipvoice[livekit,mem0]"
```

```python
from shipvoice.memory.mem0 import Mem0Agent

agent = Mem0Agent(instructions="You help callers.")
```

Set `SHIPVOICE_MEM0_KEY`. Memories belong to the caller's phone number, and a hidden number gets none.
Read more: [Mem0](https://docs.shipvoice.dev/memory/mem0), [Zep](https://docs.shipvoice.dev/memory/zep), [Memanto](https://docs.shipvoice.dev/memory/memanto).

## Knowledge

Your agent answers from your own documents: a price list, opening hours, a policy. `Knowledge` copies a
source into a vector database and gives the agent one search tool:

```sh
pip install "shipvoice[livekit,google-drive,qdrant]"
```

```python
from shipvoice.knowledge import Knowledge
from shipvoice.knowledge.google_drive import GoogleDrive
from shipvoice.vectordb.qdrant import Qdrant

knowledge = Knowledge(
    source=GoogleDrive(items=["https://drive.google.com/drive/folders/..."]),
    db=Qdrant(),
)
await knowledge.sync()  # run it when your documents change

agent = Agent(instructions="You help callers.", tools=knowledge.tools())
```

On a call, prefer [searching before every reply](https://docs.shipvoice.dev/knowledge/agent): the model can't skip it, and LiveKit keeps its early draft reply.

```python
from shipvoice.knowledge.agent import KnowledgeAgent

agent = KnowledgeAgent(instructions="You help callers.", knowledge=knowledge)
```

It reads only what you list, and a slow database never stops the call. Sources:
[Notion](https://docs.shipvoice.dev/knowledge/notion), [Google Drive](https://docs.shipvoice.dev/knowledge/google-drive).

### Vector databases

[Qdrant](https://docs.shipvoice.dev/vectordb/qdrant), [pgvector](https://docs.shipvoice.dev/vectordb/pgvector), [Pinecone](https://docs.shipvoice.dev/vectordb/pinecone), [Moss](https://docs.shipvoice.dev/vectordb/moss), [Weaviate](https://docs.shipvoice.dev/vectordb/weaviate), [Turbopuffer](https://docs.shipvoice.dev/vectordb/turbopuffer), [Zilliz](https://docs.shipvoice.dev/vectordb/zilliz), [MongoDB Atlas](https://docs.shipvoice.dev/vectordb/mongodb), [Elastic](https://docs.shipvoice.dev/vectordb/elastic), [Redis](https://docs.shipvoice.dev/vectordb/redis), [Azure AI Search](https://docs.shipvoice.dev/vectordb/azure_search) and [Cloudflare Vectorize](https://docs.shipvoice.dev/vectordb/vectorize) work the same way in `Knowledge`,
so you can change one for another. To bring your own, write a `shipvoice.vectordb.VectorDB`.

## Storage and cache

[S3](https://docs.shipvoice.dev/storage/s3) keeps files in a bucket of your own: AWS S3, Cloudflare R2, Railway or any
S3-compatible store. [Redis or Valkey](https://docs.shipvoice.dev/cache/redis) keeps an answer for a while, shared by every worker:

```sh
pip install "shipvoice[s3,cache]"
```

```python
from shipvoice.cache.redis import RedisCache
from shipvoice.storage.s3 import S3

await S3().put("calls/1.ogg", audio)
await RedisCache().set("hours", b"9 to 5", seconds=60)
```

## Transcript redaction

A small redactor masks what a caller should never find in your database: SIN, card, phone, bank, passport, health card,
driver's licence and immigration (UCI) numbers, card expiry and security codes, dates of birth, addresses, emails, and
the names you pass from your CRM. It reads numbers the way speech to text writes them ("four one six, double five"), and
a number read out in parts, with "uh" or the agent's "okay" between them, is still caught. It runs in your agent's
process as WebAssembly, with no way to open a file or a socket, and it is written in
[Blood](https://github.com/anomalyco/blood).

```sh
pip install "shipvoice[redact]"
```

```python
from shipvoice.redact.livekit import redacted


async def save(ctx, transcript):
    await db.save(ctx.room.name, transcript.text())  # "[SIN]", never the number


@server.rtc_session(
    agent_name="front-desk", on_session_end=redacted(save, names=["John Doe"])
)
async def entrypoint(ctx): ...
```

[Read about transcript redaction](https://docs.shipvoice.dev/redact).

## Learning

When a caller asks what your agent cannot answer, the question is kept. Answer it with one command, and the agent has it
from the next call, with nothing to paste or redeploy. If a teammate answered on the call, their exact words are kept
too, and you only approve them. Repeats are merged. Without a redactor, calls are learned from as they were said.

```sh
pip install "shipvoice[learning,redact]"
```

```python
from shipvoice.learning import Learner
from shipvoice.redact.local import LocalRedactor

# Your session's model, your agent's instructions, and the call masked first.
learner = Learner(redactor=LocalRedactor())


@server.rtc_session(agent_name="front-desk", on_session_end=learner.at_end())
async def entrypoint(ctx):
    await session.start(agent=FrontDesk(), room=ctx.room)
    learner.attach(ctx, session)
```

```sh
shipvoice-sdk learning
```

[Read about learning](https://docs.shipvoice.dev/learning).

## Plugins

Each one gives your agent tools, and every page starts with the keys you need.

| For | Plugin | What your agent can do |
| --- | --- | --- |
| Calendar | [Cal.com](https://docs.shipvoice.dev/plugins/calcom), [Google Calendar](https://docs.shipvoice.dev/plugins/google-calendar), [Setmore](https://docs.shipvoice.dev/plugins/setmore) | Offer open times, then book, move or cancel |
| CRM | [Attio](https://docs.shipvoice.dev/plugins/attio), [Bigin](https://docs.shipvoice.dev/plugins/bigin) | Find the caller's deals, open one, move it along |
| Telephony | [Twilio](https://docs.shipvoice.dev/plugins/twilio) | Text the caller from your number |
| Email | [Gmail](https://docs.shipvoice.dev/plugins/gmail), [Instantly](https://docs.shipvoice.dev/plugins/instantly) | Email the caller, or add them to your follow-ups |
| Messaging | [Slack](https://docs.shipvoice.dev/plugins/slack), [Photon](https://docs.shipvoice.dev/plugins/photon) | Take a message for your team, or message the caller |
| Enrichment | [Treg](https://docs.shipvoice.dev/plugins/treg) | Look up a company or a person, under a spend cap |

For example, to book appointments in your own Cal.com:

```sh
pip install "shipvoice[calcom]"
```

```python
from livekit.agents import Agent
from shipvoice.plugins.calcom import plugin
from shipvoice.sdk.livekit import tools

agent = Agent(
    instructions="You book cleanings for a dental clinic.",
    tools=tools(plugin, zone="America/Toronto"),
)
```

Set `SHIPVOICE_CALCOM_API_KEY` and `SHIPVOICE_CALCOM_EVENT_TYPE_ID`, and your agent can offer open
times, then book, move or cancel. The [Cal.com page](https://docs.shipvoice.dev/plugins/calcom)
has the full example.

## Build your own plugin

Is the service you use missing? Start a plugin with one command:

```sh
uvx --from shipvoice shipvoice-sdk new integration acme
```

You write the calls to your service. ShipVoice gives the agent the tools, what it says, and the
limits per call. [Follow the guide](https://docs.shipvoice.dev/build-your-own-plugin), or read
[the SDK page](https://github.com/shipvoicekit/shipvoice/blob/main/docs/sdk.md) for the details.

Want something to build? See [Ideas](https://docs.shipvoice.dev/ideas). Built something? [Add it](https://docs.shipvoice.dev/builds).

## Contribute

Found a bug, or missing a plugin? [Open an issue](https://github.com/shipvoicekit/shipvoice/issues).

<details>
<summary>Run the tests</summary>

```sh
git clone https://github.com/shipvoicekit/shipvoice && cd shipvoice
uv sync --all-extras --no-extra strands --no-extra vela-pico
uv run --with pytest==9.1.1 --with pytest-asyncio==1.5.0 --with pytest-timeout==2.4.0 pytest
```

</details>

Building something with it? Send me a clip on [X](https://x.com/mahimaica). I love seeing what you
build.

## Licence

[MIT licensed](https://github.com/shipvoicekit/shipvoice/blob/main/LICENSE).

## ShipVoice Pro

Want it all finished? [ShipVoice Pro](https://shipvoice.dev) is the voice agent platform you host
yourself. It's built on this package.
