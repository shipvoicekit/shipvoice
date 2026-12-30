# The comparison in `docs/redact.md`

Everything behind the table in [docs/redact.md](../../docs/redact.md), so you can check the numbers or try your own
calls. The redactor is rules, not a trained model, so there are no weights or training data here.

| File | What it holds |
| --- | --- |
| `calls.json` | 22 short calls with 37 values marked as `{{KIND\|value}}`, and the two names given to `LocalRedactor` |
| `misheard.json` | 44 short calls with 66 values the way speech to text gets them wrong, for this redactor only |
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

Add `misheard.json` to the first command to score that set. Change `score` to `time` for the load time, the run time and the peak memory. GLiNER downloads its model from Hugging
Face the first time. Times depend on your machine, and move between runs on the same one.

## How it is scored

- A value counts as caught only when every letter and digit of it is masked, under any label.
- A false mask is a masked piece of text with no marked value in it. City and country names are not marked.
- Presidio, scrubadub and GLiNER read each call as one text, so they have the question as well as the answer.

`LocalRedactor` caught 31 with 1 false mask on its first run. We then fixed the false mask and two misses, so `run.py` now
prints 33 and 0. The other three print the same as in `first-run/`.

`misheard.json` was written before the rules it checks, in two halves, by the author of those rules. 0.27.1 caught 14 of
its 66 values with 5 false masks. The new rules caught 64 with 7 on their first run, and 65 with 5 after we fixed what
that run showed. No other tool was run on it.
