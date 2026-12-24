# zep: `shipvoice[zep]`

Long-term caller memory in Zep, for a LiveKit Agents agent.

`ZepAgent` from `shipvoice.memory.zep` is a drop-in for LiveKit's `Agent`: it takes every `Agent` argument, sends each caller turn to Zep, and puts what Zep knows about the caller into the turn as notes before the reply. Only the wait for those notes holds up the reply, for at most two seconds; saves run in the background and finish before the call ends. It needs the STT, LLM and TTS pipeline; with a realtime model, use the tools below.

Or, for chosen notes only, `tools(plugin)` from `shipvoice.sdk.livekit`, with `from shipvoice.memory.zep import plugin`, gives two tools: `zep_remember` keeps one short note for the caller's next call, and `zep_recall` finds what was kept. The key is `SHIPVOICE_ZEP_KEY`; `SHIPVOICE_ZEP_URL` points at a self-hosted Zep, and `SHIPVOICE_ZEP_SCOPE` keeps two businesses on one account apart. Without a key there are no tools.

The memory belongs to the caller's phone number, which goes to Zep as the user id (`phone-<digits>`, after the scope when set). With no number or a withheld one, memory is off for the call. A number can be faked, so never use memory to prove who someone is. One set of tools keeps at most five notes; build it once per call.

Entry points: `memory.zep`. Install it with `pip install "shipvoice[zep]"`, which pins `zep-cloud==4.2.0`.
