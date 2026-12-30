# Learning what your agent could not answer: `shipvoice.learning`

When a caller asks something your agent cannot answer, the question is kept, with the caller's exact words. You answer
it with one command, and from the next call your agent has the answer. If a teammate was on the call and answered it,
their answer is kept too, and you only approve it. The same question asked again is merged. What the agent already
knows, and one-time favours such as moving one caller's booking, are left out. Nothing reaches the agent until a person
approves it.

```bash
pip install "shipvoice[learning]"
```

Needs Python 3.11 or newer. LiveKit's starter project says `requires-python = ">=3.10, <3.15"`: change it to
`">=3.11, <3.15"` first, or `uv add` finds no version to install.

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

`Learner()` learns with the model your agent talks with, and treats your agent's instructions as what it already
knows. To learn with another one, pass `llm="openai/gpt-4.1-mini"`: the caller never waits for it.
Without `redactor`, the model and the store get the call as it was said, so a quote can hold a phone number or a
name. With it, the call is masked first, the caller's and teammates' names included.
`attach` goes after `session.start`. `at_end` runs your own function first, then learns from the call.
`save` must be a module-level function, because LiveKit sends it to the job's process by pickling.

## Answer and approve

```console
$ shipvoice-sdk learning
2 waiting. Enter skips, q stops.

What are your hours?  (1 call)
  Teammate: "nine to five"
  Answer: Nine to five.
  [a]pprove [e]dit [r]eject: a
  Approved.

Is there parking?  (3 calls)
  Caller: "is there anywhere to park"
  Type the answer, or [r]eject: Free, behind the building.
  Approved.

Your agent uses this from its next call.
```

There is nothing to paste and nothing to redeploy. `shipvoice-sdk learning --approved` changes an answer or takes it
away. The command reads the same `SHIPVOICE_LEARNING_URL` as your agent; to take it from a file, run
`uv run --env-file .env.local shipvoice-sdk learning`.

At the start of each call, `attach` adds the 100 most recently asked approved answers to the agent's instructions, and to those of
any agent it hands off to. Past 100, or when answers belong in your knowledge base, pass `teach=False` and move them
there from `learner.store`.

When a teammate later gives a different answer to an approved question, it comes back to you with both. Your agent
keeps the old one until you decide:

```console
Is there parking?  (4 calls)
  Teammate: "parking is five dollars now"
  Your agent says: Free, behind the building.
  New answer: Parking is five dollars.
  [a]pprove the new one [k]eep the old [e]dit [r]eject both: a
  Approved.
```

If you keep the old one, it comes back the next time a teammate says otherwise.

To approve from your own page or a Slack button instead:

```python
await learner.store.decide(suggestion.id, "approved", "Free, behind the building.")
```

## How it learns

LiveKit's session listens to one person: the caller. `attach` starts a second session for each person who joins after
the caller, which only turns their speech into text and never speaks, using your session's speech-to-text. The caller's
words come from the main session's transcript, so they are kept even while your agent stays quiet after a handoff.

When the call ends, one model call reads it, with what the agent knows and the 50 newest questions so far. It adds
nothing to the time your agent takes to reply, but it is one model call for every call both sides spoke on (a second if
the reply is not valid JSON, and a small one for each approved question a teammate answers again). Each question must
quote the caller, and each answer the teammate, word for word. The quote is checked in code against what they said, and anything without one is left out. A call the caller
never spoke on makes no model call.

## Settings

```python
Learner(
    llm="openai/gpt-4.1-mini",  # a LiveKit LLM, or a LiveKit Inference model name
    known=INSTRUCTIONS,  # what the agent already knows
    scope="Office facts: hours, fees, parking.",
    redactor=LocalRedactor(),  # from shipvoice[redact]: mask the call first
    store="postgresql://...",  # where suggestions are kept, or your own Store
    on_suggestion=tell_team,  # async (ctx, suggestion)
    teach=False,  # don't add approved answers to the instructions
)
```

Every argument is optional. Redaction is off unless you pass `redactor`; with it, the model and the store only see
the masked call. `needs_person` is true for a suggestion with no answer yet, or whose answer holds a mask such as
`[ADDRESS]`: a person fills it in. Until then it never reaches the agent, even if approved.

`on_suggestion` is told each new suggestion, and each one heard again that still waits for a person: a good place for a
Slack message. A suggestion carries `question`, `answer`, `quotes` (each with the words as they were transcribed, who
said them, and the call's job id) and `status`: `unanswered`, `open`, `approved` or `rejected`. An `approved` one
with a `newer` answer is waiting too: pass the one you choose to `decide`. Show the quotes next to
the answer wherever a person approves it.

## Where suggestions are kept

Set `SHIPVOICE_LEARNING_URL` for your agent and wherever you run the command:

| Your agent runs on | Use |
| --- | --- |
| Your laptop, or one server that keeps its disk | Nothing to set: a SQLite file, `learning.db`, in the working directory |
| LiveKit Cloud, containers, or more than one server | `postgresql://...`, any Postgres such as Neon or Supabase |

A deploy starts new containers, and a file in the old ones goes with them. On Postgres, two tables,
`shipvoice_learning_suggestions` and `shipvoice_learning_quotes`, are made on first use, so the user in the URL needs to
be able to create tables that first time. Suggestions and quotes are kept, never transcripts. For another database, pass your own
`Store` with four methods: `recent`, `add`, `add_quote` and `decide`.

A rejected suggestion stays in the store, so the same question is not suggested again. After 50 newer questions, only
the same wording is recognised.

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
learned.new  # answered by a teammate, or still unanswered
learned.repeats  # earlier ones heard again, with the new quote added
learned.left_out  # each with a reason: answered, known, one_time, out_of_scope or no_quote
```

## Limits

- To hear a teammate's answer, the agent's job must stay in the room after they join. In LiveKit's warm transfer guide
  the agent leaves then, and a plain SIP transfer (REFER) takes the caller out of LiveKit. On those calls the question
  is still kept, and you answer it yourself.
- Whether a question went unanswered is the model's judgement. Reject what it should not have kept, and it stays away.
- Whether a teammate's answer goes against an approved one is the model's judgement too. For a question that 50 newer
  ones have pushed back there is no such check, so the same answer in other words can come back to you as a new one.
- With a redactor, a changed address or phone number is not noticed, because the model only sees a mask. Change it with
  `shipvoice-sdk learning --approved`.
- Approved answers are read in the moment after `attach`. If the database is slow or down, the call starts, or goes on,
  without them.
- If your code replaces the agent's instructions during a call (`update_instructions`), the approved answers go with
  the old ones.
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
