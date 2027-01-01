# Decisions example

Kai, a receptionist that asks a decision model about each caller turn before it replies:
"does the caller want a person?" If yes, it runs `transfer_to_human`. The model,
[MOBIUS-1 Flash](https://huggingface.co/vllm-sr/mobius-1-flash), runs inside your agent
server on your own GPU, so the caller's words are not sent to a decision model provider.
All of the code is in [`agent.py`](agent.py), with the new lines marked.

## Run

You need a 16 GB NVIDIA card.

```sh
cp .env.example .env   # fill in your LiveKit project's keys
uv run hf download vllm-sr/mobius-1-flash-FP8 --revision 1605cd405eba4a812ff7204cc465950428260278
uv run agent.py console
```

Say "Can I talk to a real person?".

## Another model

Each model has its own class and its own extra. Change the extra in `pyproject.toml` and the
class in `agent.py`; the rest of the agent stays the same.

| Model | Extra | Class | Runs on |
| --- | --- | --- | --- |
| [MOBIUS-1 Flash](https://huggingface.co/vllm-sr/mobius-1-flash) | `shipvoice[mobius]` and its engine | `Mobius()` | a 16 GB NVIDIA card |
| [Strands Decider E4B](https://huggingface.co/StrandsAgents/strands-decider-E4B-gemma4-v2-2611) | `shipvoice[strands]` | `Strands()` | an NVIDIA card, see below |
| [vela3.1-pico](https://huggingface.co/vllm-sr/vela3.1-pico-150m) | `shipvoice[vela-pico]` | `VelaPico()` | a CPU |

- **Strands** used 15.2 GB on a 48 GB L40S. Its makers ask for a 40 GB card. Smaller cards
  are not tested. Typed calls: 47 to 77 ms for the guardrail's question and 84 to 107 ms for
  the register's four. It answers one request at a time: when four callers finish a turn
  together, the register's questions take 224 to 345 ms, past its 0.2 s limit.
- **vela3.1-pico** is small, so test it on your own calls before you trust it. On 57 made-up
  turns, with the question, the whole call and the 0.8 cut-off that `agent.py` uses, it
  caught 4 of the 5 callers who asked for a person, and was wrong on 1 of the other 52. The
  question's wording matters: a shorter one, on the caller's last turn alone, was wrong on 3.
  Typed calls showed the same: it did not act on "What are your hours on Friday?", but it also
  missed "Could somebody human take over from here?". Pick your cut-off from your own calls.
  On 4 CPU cores one check took 57 ms (median), and 95 in 100 took 122 ms or less.
  Four turns at the same instant can pass the register's 0.2 s limit. On Linux, install torch
  from [its CPU index](https://docs.astral.sh/uv/guides/integration/pytorch/), or you get the
  much larger CUDA build.

## Agents on machines without a GPU

Run the engine on a GPU machine in the same private network. It has no login, so never
put it on the internet:

```sh
vllm-srun serve vllm-sr/mobius-1-flash-FP8 --served-model-name mobius-1-flash --host GPU_MACHINE_PRIVATE_IP --port 8100
```

LiveKit's own class reaches it, with no ShipVoice code:

```python
model = inference.DecisionModel(
    "mobius-1-flash",
    base_url="http://GPU_MACHINE:8100/v1",
    api_key="local",
    api_secret="any-placeholder-of-32-characters-or-more",
)
```

## Notes

- On one NVIDIA L40S, typed calls: the guardrail's question took 39 to 46 ms and the
  register's four questions 44 to 48 ms. With two calls at once, up to 97 ms. The first
  text of a new length can take about 0.3 s, and the register stops waiting after 0.2 s.
  Slower cards may miss that limit often.
- `Mobius()` also goes to `Register(..., decision_model=Mobius())`. The guardrail asks
  first and the register after it, so a turn waits for both.
- Import `Mobius` at the top of your file. Inside the entrypoint is too late for LiveKit to
  load the model.
- On NVIDIA cards the model uses the engine's fused kernels, which the engine itself turns
  on only for AMD. They can move a probability slightly: on one L40S, 0 of 228 decisions
  changed, and the largest move was 0.057. `SHIPVOICE_DECISION_KERNELS=engine` turns them off.
- LiveKit may log a memory warning for the process that holds the model. That is expected.
- Download the model first: LiveKit gives a model five minutes to load.
- If the model does not load, LiveKit logs `error initializing inference runner`, the
  server still takes calls, and the checks do nothing. Watch for that line.
