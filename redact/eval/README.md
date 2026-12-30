# The comparison in `docs/redact.md`

Everything behind the table in [docs/redact.md](../../docs/redact.md), so you can check the numbers or try your own
calls. The redactor is rules, not a trained model, so there are no weights or training data here.

| File | What it holds |
| --- | --- |
| `calls.json` | 22 short calls with 37 values marked as `{{KIND\|value}}`, and the two names given to `LocalRedactor` |
| `hour.jsonl` | The one-hour call: 1,864 turns of generated small talk with numbers in it, for speed only |
| `run.py` | Scores or times one tool |
| `first-run/` | What each tool printed the first time it saw the calls. These are the published scores |
| `presidio.txt`, `scrubadub.txt`, `gliner.txt` | The versions we ran |

We wrote every call and made up every value.

From the root of the repository, with [uv](https://docs.astral.sh/uv/):

```sh
uv run --extra redact python redact/eval/run.py score localredactor
uv run --isolated --no-project --python 3.13 --with-requirements redact/eval/presidio.txt python redact/eval/run.py score presidio
uv run --isolated --no-project --python 3.11 --with-requirements redact/eval/scrubadub.txt python redact/eval/run.py score scrubadub
uv run --isolated --no-project --python 3.11 --with-requirements redact/eval/gliner.txt python redact/eval/run.py score gliner
```

Change `score` to `time` for the load time, the run time and the peak memory. GLiNER downloads its model from Hugging
Face the first time. Times depend on your machine, and move between runs on the same one.

## How it is scored

- A value counts as caught only when every letter and digit of it is masked, under any label.
- A false mask is a masked piece of text with no marked value in it. City and country names are not marked.
- Presidio, scrubadub and GLiNER read each call as one text, so they have the question as well as the answer.

`LocalRedactor` caught 31 with 1 false mask on its first run. We then fixed the false mask and one miss, so `run.py` now
prints 32 and 0. The other three print the same as in `first-run/`.
