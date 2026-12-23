# Registers example

Kai, a receptionist built on LiveKit Agents, speaks one way to a first-time caller and
another to a regular. It changes register for a bill or a booking, and for an upset,
confused or hurried caller. All of the code is in [`agent.py`](agent.py); the only
difference from a plain LiveKit agent is that `Kai` subclasses `RegisterAgent` and passes
its `Rules`.

## Run

```sh
cp .env.example .env   # fill in OPENAI_API_KEY
uv run agent.py console
```

Say "I'm in a hurry" or "I don't understand" and the next reply changes. When the call
ends, the log lists each reply's register.

## Notes

- The moment phrases are English only. Pass `moment_model=openai.DecisionModel()` to read
  moments the phrases miss, in any language.
- A realtime model gets the rules in its instructions, but no per-reply moments.
- With `tone=True`, moments are also read from the voice profile a speech-to-text reports.
- The default thresholds are starting values, not tuned on real calls.
