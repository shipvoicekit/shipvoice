# zep: `shipvoice[zep]`

Long-term caller memory in Zep, for a LiveKit Agents agent.

`ZepAgent` from `shipvoice.memory.zep` is a drop-in for LiveKit's `Agent`: it takes every `Agent` argument, reads what Zep knows about the caller once, when the call starts, while the agent greets them, and puts those notes into every reply. The notes go in inside the reply (`llm_node`), on a copy of the chat, so the conversation history stays clean and LiveKit's early draft of the reply is kept. Once they are in, memory adds no wait to a reply: the wait has moved to the greeting, and the first reply waits at most two seconds for whatever is left of it. With `memory_per_turn=True` each turn is also searched by what the caller just said, as Zep's own LiveKit guide does, at the cost of one lookup per reply. Each caller turn is sent to Zep in the background, and saves finish before the call ends. The notes are marked as unverified: caller ID can be faked, so the model is told not to say personal details back until the caller has confirmed who they are. It needs the STT, LLM and TTS pipeline; with a realtime model, use the tools below.

Or, for chosen notes only, `tools(plugin)` from `shipvoice.sdk.livekit`, with `from shipvoice.memory.zep import plugin`, gives two tools: `zep_remember` keeps one short note for the caller's next call, and `zep_recall` finds what was kept. The key is `SHIPVOICE_ZEP_KEY`; `SHIPVOICE_ZEP_URL` points at a self-hosted Zep, and `SHIPVOICE_ZEP_SCOPE` keeps two businesses on one account apart. Without a key there are no tools.

The memory belongs to the caller's phone number, which goes to Zep as the user id (`phone-<digits>`, after the scope when set). With no number or a withheld one, memory is off for the call. A number can be faked, so never use memory to prove who someone is. One set of tools keeps at most five notes; build it once per call.

Entry points: `memory.zep`. Install it with `pip install "shipvoice[zep]"`, which pins `zep-cloud==4.2.0`.
