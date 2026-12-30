# Learning from your team: `shipvoice.learning`

When a teammate joins a call and answers what the agent could not, the question and their answer become a suggestion,
with the teammate's exact words. A question asked again on a later call is merged into the same suggestion. What the
agent already knows, and one-time favours such as moving one caller's booking, are left out. Nothing reaches the agent
until a person approves it.

```bash
pip install "shipvoice[learning]"
```

## Add it to your agent

```python
from livekit.agents import AgentServer, AgentSession, JobContext

from shipvoice.learning import Learner
from shipvoice.redact.local import LocalRedactor

learner = Learner(redactor=LocalRedactor())  # pip install "shipvoice[learning,redact]"
server = AgentServer()


# Your own session end function, if you have one.
async def save(ctx: JobContext) -> None: ...


@server.rtc_session(agent_name="front-desk", on_session_end=learner.at_end(save))
async def entrypoint(ctx: JobContext) -> None:
    session = AgentSession(stt=..., llm=..., tts=..., vad=...)
    await session.start(agent=FrontDesk(), room=ctx.room)
    learner.attach(ctx, session)
```

`Learner()` learns with your session's own model and treats your agent's instructions as what it already knows.
Without `redactor`, the model and the store get the call as it was said, so a quote can hold a phone number or a
name. With it, the call is masked first, the caller's and teammates' names included.
`attach` goes after `session.start`. `at_end` runs your own function first, then learns from the call.
`save` must be a module-level function, because LiveKit sends it to the job's process by pickling.

## How it hears the teammate

LiveKit's session listens to one person: the caller. `attach` starts a second session for each person who joins after
the caller, which only turns their speech into text and never speaks, using your session's speech-to-text. The caller's
words come from the main session's transcript, so they are kept even while your agent stays quiet after a handoff.

When the call ends, a call with no teammate turns is done: no model call, no cost. Otherwise one model call reads the
call, what the agent knows and the 50 newest suggestions so far. Each answer it returns must quote the teammate word
for word. The quote is checked in code against what the teammate said, and an answer without one is left out.

## Settings

```python
Learner(
    llm="openai/gpt-4.1-mini",  # a LiveKit LLM, or a LiveKit Inference model name
    known=INSTRUCTIONS,  # what the agent already knows
    scope="Office facts: hours, fees, parking.",
    redactor=LocalRedactor(),  # from shipvoice[redact]: mask the call first
    store=MyStore(),  # where suggestions are kept
    on_suggestion=tell_team,  # async (ctx, suggestion)
)
```

Every argument is optional. Redaction is off unless you pass `redactor`; with it, the model and the store only see
the masked call. If an answer holds a
mask such as `[ADDRESS]`, the suggestion comes back with `needs_person=True` so a person fills it in.

`on_suggestion` is told each new suggestion, and each open one heard again. A suggestion carries `question`, `answer`,
`quotes` (each with the teammate's words as they were transcribed, and the call's job id) and `status`. Show the quotes
next to the answer wherever a person approves it.

## Where suggestions are kept

By default, a SQLite file, `learning.db` in the working directory, or the path in `SHIPVOICE_LEARNING_URL`
(`sqlite:///path/learning.db`). It keeps suggestions and quotes, never transcripts.

A SQLite file suits one agent machine that keeps its disk. If your agent's container is replaced on each deploy, the
file goes with it: write your own `Store` with four methods (`recent`, `add`, `add_quote`, `decide`) to keep them in
your database.

To approve or reject a suggestion:

```python
await learner.store.decide(suggestion.id, "approved")
```

A rejected suggestion stays in the store, so it is not suggested again. Approving one does not change your agent:
add the answer to your instructions or knowledge base yourself.

## Past calls

`learn` is the function underneath, for calls you already have:

```python
from shipvoice.learning import learn
from shipvoice.redact import Turn

learned = await learn(
    [
        Turn("caller", "Is there parking?"),
        Turn("teammate", "Yes, free parking behind the building."),
    ],
    llm=model,
    known=INSTRUCTIONS,
)
learned.new  # suggestions not seen before
learned.repeats  # earlier ones heard again, with the new quote added
learned.left_out  # each with a reason: known, one_time, out_of_scope or no_quote
```

## Limits

- The agent's job must stay in the room after the teammate joins. If it leaves, there is nothing to hear. LiveKit's own
  warm transfer has the agent leave once the teammate and caller are joined, so after that nothing is heard.
- A plain SIP transfer (REFER) sends the caller out of LiveKit, so those calls cannot be learned from.
- Each teammate adds a speech-to-text stream for the rest of the call.
- The agent must join the room before the teammate, or LiveKit may take the teammate for the caller.
- Callers and teammates are transcribed after the handoff: your call notice has to cover that.
- Two calls ending at once can each add the same new question. A person can reject the copy.
- A quote proves the teammate said those words, not that they support the answer: "yes" can back "Yes, nine to five".
  That is why a person approves each suggestion.
- `known` is the instructions of the agent active at `attach`. It does not follow later handoffs, and it does not know
  what a knowledge tool could answer: pass `known=` for that.
- A realtime model needs `llm=` set to a text model, and the session needs a speech-to-text to hear teammates.
- LiveKit rooms only for now.
