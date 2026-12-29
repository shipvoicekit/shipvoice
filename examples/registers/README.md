# Registers example

Kai, a receptionist built on LiveKit Agents, speaks one way to a first-time caller and
another to a regular. It changes register for a bill or a booking, and for an upset,
confused or hurried caller. All of the code is in [`agent.py`](agent.py); the only
difference from a plain LiveKit agent is `llm=Register(...)`.

## Run

```sh
cp .env.example .env   # fill in your LiveKit project's keys
uv run agent.py console
```

Say "I'm in a hurry" or "I don't understand" and the next reply changes. When the call
ends, the log lists each reply the caller heard and its register.

Say "Can I talk to a real person?" and `on_moment` hands the call to another agent, which
takes a message for the team. Put your own transfer there.

## Notes

- Registers work with an STT, LLM and TTS pipeline. A speech-to-speech model gets only
  the written rules, through `written_rules(...)` in its instructions.
- The moment phrases are English only and miss most upset callers. Pass
  `decision_model=inference.DecisionModel()` to read the moments they miss.
- The default thresholds are starting values, not tuned on real calls.
