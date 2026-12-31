# mem0: `shipvoice[mem0]`

Long-term caller memory in Mem0, for a LiveKit Agents agent.

`Mem0Agent` from `shipvoice.memory.mem0` is a drop-in for LiveKit's `Agent`: it takes every `Agent` argument, reads what Mem0 knows about the caller once, when the call starts, while the agent greets them, and puts those notes into every reply. The notes go in inside the reply (`llm_node`), on a copy of the chat, so the conversation history stays clean and LiveKit's early draft of the reply is kept. Once they are in, memory adds no wait to a reply: the wait has moved to the greeting, and the first reply waits at most two seconds for whatever is left of it. With `memory_per_turn=True` each turn is also searched by what the caller just said, as Mem0's own LiveKit guide does, at the cost of one lookup per reply. Each caller turn is sent to Mem0 in the background, and saves finish before the call ends. The notes are marked as unverified: caller ID can be faked, so the model is told not to say personal details back until the caller has confirmed who they are. It needs the STT, LLM and TTS pipeline; with a realtime model, use the tools below.

Or, for chosen notes only, `tools(plugin)` from `shipvoice.sdk.livekit`, with `from shipvoice.memory.mem0 import plugin`, gives two tools: `mem0_remember` keeps one short note for the caller's next call, and `mem0_recall` finds what was kept. The key is `SHIPVOICE_MEM0_KEY`; `SHIPVOICE_MEM0_URL` points at a self-hosted Mem0, and `SHIPVOICE_MEM0_SCOPE` keeps two businesses on one account apart. Without a key there are no tools.

The memory belongs to the caller's phone number, which goes to Mem0 as the user id (`phone-<digits>`, after the scope when set). With no number or a withheld one, memory is off for the call. A number can be faked, so never use memory to prove who someone is. One set of tools keeps at most five notes; build it once per call.

Entry points: `memory.mem0`. Install it with `pip install "shipvoice[mem0]"`, which pins `mem0ai==2.0.18`. Mem0's usage events are off unless you set `MEM0_TELEMETRY`.
