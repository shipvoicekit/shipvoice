---
name: shipvoice-registers
description: Change how a LiveKit agent speaks to each caller with ShipVoice Registers. Use when someone says "my agent sounds the same to everyone", "be warmer with regulars", "slow down when the caller is upset", "change the tone for billing calls", "make it sound less like a script". Writes rules for callers, topics, channels and moments from the agent's own calls. Not for what the agent knows or does (use shipvoice-memory-knowledge or shipvoice-add-plugin) and not for picking a voice.
license: MIT
---

# Registers

## Goal

The agent speaks one way to a first-time caller, another to a regular, and changes when the caller is upset or in a hurry. What it knows and does stays the same.

A register is a plain sentence about how to speak. It is not a script.

## Before you start

Read `.agents/shipvoice.md` if it exists. If it doesn't, find the entrypoint and the session yourself.

Check the model. Registers need a speech-to-text, LLM and text-to-speech pipeline, and `livekit-agents` 1.9.1 or newer. `Register` raises a `TypeError` on a realtime model. There, only the written rules work: see the end.

## 1. Learn how the business speaks

Read the agent's instructions. If the project has call transcripts, read a few, with the person's permission. Then ask, in one message:

1. Who calls? New people, regulars, someone else?
2. What do they call about most? Name two or three topics.
3. When does a call go wrong, and what does your best person on the phone do then?

Use their words. "Say what went wrong first, then the fix" is better than "Be empathetic".

## 2. Install and wrap the LLM

```bash
uv add "shipvoice[registers]"
```

Start from the smallest version, and add only the rules the person's answers support:

```python
from livekit.agents import AgentSession, inference
from shipvoice.registers import Moment, Register, Topic

register = Register(
    "openai/gpt-4.1-mini",
    caller="returning",
    callers={
        "first_time": "Say who you are and what you can help with.",
        "returning": "Greet them as someone you know. Skip the introduction.",
    },
    channel="phone",
    channels={"phone": "Short sentences. Spell out numbers."},
    topics=[
        Topic(id="billing", name="a bill or a payment", sounds="Calm and exact."),
        Topic(id="booking", name="a booking", sounds="Brisk and cheerful."),
    ],
    moments=[
        Moment(id="upset", sounds="Slow down. Say what went wrong first."),
        Moment(id="hurry", sounds="Short answers. Skip the small talk."),
        Moment(
            id="price_objection",
            sounds="Acknowledge it, then show the value.",
            phrases=["too expensive"],
            ask="The caller pushes back on price.",
        ),
    ],
    decision_model=inference.DecisionModel(),
)
session = AgentSession(stt="deepgram/nova-3", llm=register, tts="cartesia/sonic-3")
register.attach(session)
```

- Keep the LLM they already use. `Register` takes a LiveKit Inference name or any LiveKit LLM object.
- `caller` says which rule this call uses. Work it out in the entrypoint, from the phone number and a lookup in their system. Until there is a lookup, leave `caller` out or pass `"first_time"`. Don't hard-code `"returning"`.
- Make one `Register` per call.
- An `Agent` with its own `llm=` needs the same `register` object, or that agent speaks without it.

Built-in moments: `upset`, `confused`, `hurry`, `wants_person`, `hard_news` and `quiet`. Give one its own `sounds`, or add your own with `phrases`, `ask` or both. `quiet` runs only when the agent has a silence check: `session.generate_reply(instructions=register.quiet())`.

When rules disagree, the moment wins over the topic, the topic over the caller, and the caller over the channel.

**Keep the decision model.** The built-in phrases are English and miss most upset callers. It adds a small model call to each turn, and a reply waits at most 200 ms for it.

## 3. Move, don't repeat

Find lines about tone in the agent's instructions, such as "Be friendly and professional". Move them into rules or delete them. Two sets of tone rules fight each other. Leave facts, steps and safety rules where they are. Show the person the before and after.

## 4. Hear the difference

```bash
python agent.py console --text
```

Have the same short conversation three times: as a new caller, as a regular, and as someone upset ("This is the second time you got it wrong"). Print what the register picked at the end of each:

```python
for reply in register.replies:
    print(reply.caller, reply.topic, reply.moment, reply.reason)
```

Check that:

- The topic and moment match what was said.
- The upset reply is really different to read, not the same sentence with "I'm sorry" in front.
- No topic marker, bracket or tag shows up in the reply.
- The facts are the same all three times.

Text doesn't prove voice. Ask the person to listen to one spoken call with `python agent.py console`.

## 5. Save and report

Add the caller types, topics and moments to `.agents/shipvoice.md`. Show the person two replies to the same line side by side, and say which rule made the difference. The thresholds are starting values, not tuned on their calls, so suggest a second look after about twenty real ones.

## On a realtime model

`written_rules(...)` from `shipvoice.registers` takes the same rules and returns text for the agent's instructions. The model follows them on its own: nothing reads the caller's mood for it, and there is no record of replies.

## Common mistakes

- Rules about feelings: "Be warm." Write what a person would do: "Use their name once. Ask how the last visit went."
- Ten topics. Start with two or three.
- Putting facts in a register. "Billing: refunds take 5 days" belongs in the instructions.

Docs: https://docs.shipvoice.dev/registers.md. Working example: https://github.com/shipvoicekit/shipvoice/tree/main/examples/registers
