# Cloudflare Realtime SFU example

A browser voice call: your mic goes to Cloudflare Realtime SFU, and a LiveKit Agents voice
agent (OpenAI STT, LLM and TTS, Silero VAD) answers on its own track. All of the code is in
[`agent.py`](agent.py).

## Run

```sh
cp .env.example .env   # fill in CF_APP_ID, CF_APP_SECRET, OPENAI_API_KEY
uv run agent.py
```

Open the URL it prints and press **Start call**.

Cloudflare connects to your server over https. If `PUBLIC_URL` is empty and
[cloudflared](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/)
is installed, the server opens a quick tunnel and prints its URL. Otherwise, set `PUBLIC_URL`
to an https URL that reaches port 8080.

The page shows live call stats: the browser's WebRTC numbers, the agent's per-turn latency,
and the audio from the SFU in each direction. The server logs the same stats when a call ends.

## Video, captions and chat

[`vision_agent.py`](vision_agent.py) is the same agent with eyes: it also sees the caller's
camera or screen, and the page shows live captions of both sides and takes typed chat. Its
STT, LLM and TTS run on LiveKit Inference, so it needs `LIVEKIT_API_KEY` and
`LIVEKIT_API_SECRET` in `.env` instead of an OpenAI key. `VISION_LLM` picks another LiveKit
Inference LLM; it has to take images.

```sh
uv run vision_agent.py
```

Press **Start call**, then **Share camera** or **Share screen**, and ask "what do you see?".
Type in the chat box and the agent answers that too.

| | What the agent gets | In a LiveKit room this is |
| --- | --- | --- |
| Video | the caller's camera or screen, about one JPEG frame a second | `session.input.video` from RoomIO |
| Captions | the caller's and the agent's words, as they are spoken | the `lk.transcription` text stream |
| Chat | messages the caller types | the `lk.chat` text stream |

These follow LiveKit's own `room_options`, so an agent written for a LiveKit room works
unchanged. With a realtime model (Gemini Live, OpenAI realtime),
`room_options=RoomOptions(video_input=True)` is enough. LiveKit sends video only to realtime
models, so an STT, LLM and TTS agent attaches the newest frame itself, in `llm_node` (which
runs before every reply, spoken or typed):

```python
from shipvoice.anysfu.transports import cloudflare


class Assistant(Agent):
    def llm_node(self, chat_ctx, tools, model_settings):
        frame = cloudflare.latest_frame(self.session)
        chat_ctx = cloudflare.with_latest_frame(
            chat_ctx, frame, max_size=768, detail="auto"
        )
        return Agent.default.llm_node(self, chat_ctx, tools, model_settings)
```

One picture goes to the LLM per reply, on a copy of the context, so tokens grow with replies,
not with seconds of video. With gpt-4.1-mini a 720p frame was about 1,450 input tokens, at
768 px about 500, and at 512 px with `detail="low"` about 200 (too small to read text).
`VISION_IMAGE_MAX_SIZE` and `VISION_IMAGE_DETAIL` set these in the example. Decoding the
frames needs Pillow, which `pip install "shipvoice[cloudflare]"` brings.

Captions and chat are on by default; `text_output=False` turns captions off, and `text_input`
takes your own callback for typed messages. The page gets them over one WebSocket,
`GET /api/events?callId=`:

- out: `{"type": "transcription", "id", "role": "user" | "agent", "text", "final"}` as the
  words come, `{"type": "state", "state"}` when the agent starts listening, thinking or
  speaking, and `{"type": "chat", "role": "user", "text"}` for each chat message it handled
- in: `{"type": "chat", "text": "..."}`

Video, captions and chat are Cloudflare only; Daily calls are audio only for now. Phones can
share the camera but not the screen.

## Meetings (experimental)

[`meeting_agent.py`](meeting_agent.py) puts the same agent in a
[RealtimeKit](https://developers.cloudflare.com/realtime/realtimekit/) meeting, next to the
people in it:

```python
cloudflare.run_app(server, mode="meeting")
```

It needs four keys in `.env`, and none of the ones above except `OPENAI_API_KEY`:

- `CF_ACCOUNT_ID`, and `CF_API_TOKEN` with the Realtime Admin permission
- `RTK_APP_ID` and `RTK_MEETING_ID`, your RealtimeKit app and the meeting to join
- `RTK_PRESET` if your app has no `group_call_participant` preset

```sh
uv run meeting_agent.py meeting-setup   # once: installs Cloudflare's RealtimeKit SDK
uv run meeting_agent.py
```

This runs Cloudflare's own web SDK, unchanged. Cloudflare doesn't support or endorse using it
this way. The SDK is JavaScript, so it needs Node.js 20 or newer. It runs in a headless Chrome by
default. `engine="node"` runs it in Node alone, with no browser and much less memory; it is
newer, so try it on your own meetings first.

The agent joins at once and starts talking when someone else is there. It hears everyone as
one voice, and your entrypoint runs once for the whole group, with the first person as the
participant. When everyone has left, that session ends and the agent waits for the next
people. When a host mutes the agent, nobody hears it; when a host removes it, it stops.

## Phone calls (beta)

The same `agent.py` answers phone calls through Cloudflare's SIP dial-in:

```sh
uv run agent.py phone-setup   # SIP address -> .env (CF_SIP_*), prints the SIP URI
uv run agent.py start
```

Send your number's calls to the SIP URI with `CF_SIP_USERNAME` and `CF_SIP_PASSWORD`. On
Twilio, use the TwiML Bin that `phone-setup` prints, or set the number's voice URL to
`<PUBLIC_URL>/sip/twiml/<CF_SIP_TWIML_TOKEN>` (with a quick tunnel the URL changes on every
start; the server logs it). The caller's number is the SIP participant's `sip.phoneNumber`
attribute. On incoming calls: no DTMF, no transfer, no hang-up.

### Calling out

Twilio places the call and Cloudflare receives it as an incoming one; the agent starts
when the customer answers. Set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
`TWILIO_PHONE_NUMBER` and `CF_PHONE_ALLOW` (the prefixes it may call, such as `+1`), then:

```sh
uv run agent.py dial +15555550142
```

A transfer rings for 20 s, then the customer hears that nobody is available. Limits: one
server only, no DTMF, and a call nobody answers still uses about a minute of Twilio SIP
time. A new SIP address needs about 90 s before its first call.
