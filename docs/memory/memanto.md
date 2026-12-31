# Memanto: `shipvoice[memanto]`

Long-term caller memory in [Memanto](https://memanto.ai), for a LiveKit Agents agent.

`MemantoAgent` from `shipvoice.memory.memanto` is a drop-in for LiveKit's `Agent`: it takes every `Agent` argument, and before each reply it recalls what Memanto keeps about the caller and puts it into the turn as notes. Only that recall holds up the reply, for at most two seconds. Turns are not saved one by one: when the call ends, Memanto reads the call and keeps what is worth keeping as typed memories (a fact, a preference, a commitment), and those saves finish before the call is over. It needs the STT, LLM and TTS pipeline; with a realtime model, use the tools below.

Or, for chosen notes only, `tools(plugin)` from `shipvoice.sdk.livekit`, with `from shipvoice.memory.memanto import plugin`, gives two tools: `memanto_remember` keeps one short note for the caller's next call, and `memanto_recall` finds what was kept. Without a key there are no tools.

The key is `SHIPVOICE_MEMANTO_KEY`, a Memanto Cloud key (`mk_...`). One Memanto agent holds a business's callers: `SHIPVOICE_MEMANTO_AGENT` names it (`shipvoice` unless you set it), and it is made the first time a call finds it missing, which needs an account admin's key. `SHIPVOICE_MEMANTO_SCOPE` keeps two businesses on one Memanto agent apart, and `SHIPVOICE_MEMANTO_URL` points elsewhere than `https://api.memanto.ai`.

The memory belongs to the caller's phone number. Each caller's memories carry a tag made from a hash of it, so the number itself never reaches Memanto, and every read keeps only memories with that caller's tag. With no number or a withheld one, memory is off for the call. A number can be faked, so never use memory to prove who someone is.

Entry points: `memory.memanto`. Install it with `pip install "shipvoice[memanto]"`; it needs no package of its own, only httpx, which ShipVoice already uses. Memanto is open source under Apache 2.0; Memanto Cloud is a paid service with a free trial.
