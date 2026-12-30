"""Run one redactor on the comparison calls, or time it on a one-hour call.

python run.py score TOOL [FILE]    how many of the marked values it masks in calls.json or FILE, and what it masks by mistake
python run.py time TOOL            load time, run time and peak memory on hour.jsonl

TOOL is localredactor, presidio, scrubadub or gliner. README.md has the command for each.
"""

import asyncio
import json
import re
import resource
import sys
import time
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).parent
MARK = re.compile(r"\{\{([A-Z_]+)\|(.*?)\}\}")

GLINER_MODEL = "urchade/gliner_multi_pii-v1"
GLINER_REVISION = "1fcf13e85f4eef5394e1fcd406cf2ca9ea82351d"
GLINER_LABELS = [
    "person",
    "phone number",
    "email",
    "social insurance number",
    "credit card number",
    "credit card expiration date",
    "cvv",
    "date of birth",
    "driver's license number",
    "address",
    "bank account number",
    "passport number",
    "health insurance number",
    "postal code",
    "immigration client id",
]

Span = tuple[int, int, str]
Turns = list[tuple[str, str]]
Run = Callable[[Turns, list[str]], list[list[Span]]]


def on_text(find: Callable[[str], list[Span]]) -> Run:
    """For the tools that read plain text: give them the whole call at once, then split what they found by turn."""

    def run(turns: Turns, names: list[str]) -> list[list[Span]]:
        starts, text = [], ""
        for _, said in turns:
            starts.append(len(text))
            text += said + "\n"
        found: list[list[Span]] = [[] for _ in turns]
        for start, end, label in find(text):
            for i, (_, said) in enumerate(turns):
                low, high = max(start - starts[i], 0), min(end - starts[i], len(said))
                if low < high:
                    found[i].append((low, high, label))
        return found

    return run


def localredactor() -> Run:
    from shipvoice.redact import Turn
    from shipvoice.redact.local import LocalRedactor

    redactor = LocalRedactor()

    def run(turns: Turns, names: list[str]) -> list[list[Span]]:
        done = asyncio.run(
            redactor.redact(
                [Turn(speaker, said) for speaker, said in turns], names=names
            )
        )
        found: list[list[Span]] = [[] for _ in turns]
        for r in done.redactions:
            found[r.turn].append((r.start, r.end, r.label))
        return found

    run([("caller", "hello")], [])  # the module loads on the first call
    return run


def presidio() -> Run:
    from presidio_analyzer import AnalyzerEngine

    engine = AnalyzerEngine()
    return on_text(
        lambda text: [
            (r.start, r.end, r.entity_type)
            for r in engine.analyze(text=text, language="en")
        ]
    )


def scrubadub() -> Run:
    import scrubadub as package

    scrubber = package.Scrubber()
    return on_text(
        lambda text: [(f.beg, f.end, f.type) for f in scrubber.iter_filth(text)]
    )


def gliner() -> Run:
    from gliner import GLiNER

    model = GLiNER.from_pretrained(GLINER_MODEL, revision=GLINER_REVISION)

    def find(text: str) -> list[Span]:
        return [
            (e["start"], e["end"], e["label"])
            for e in model.predict_entities(text, GLINER_LABELS, threshold=0.5)
        ]

    return on_text(find)


TOOLS = {
    "localredactor": localredactor,
    "presidio": presidio,
    "scrubadub": scrubadub,
    "gliner": gliner,
}


def unmark(turn: str) -> tuple[str, list[Span]]:
    """'I am {{NAME|John Doe}}' as the plain text and where the marked values are in it."""
    text, spans, last = "", [], 0
    for mark in MARK.finditer(turn):
        text += turn[last : mark.start()]
        spans.append((len(text), len(text) + len(mark[2]), mark[1]))
        text += mark[2]
        last = mark.end()
    return text + turn[last:], spans


def score(tool: str, calls: str) -> None:
    data = json.loads((HERE / calls).read_text(encoding="utf-8"))
    run = TOOLS[tool]()
    kinds: dict[str, list[int]] = {}
    misses, false = [], []
    for call in data["calls"]:
        marked = [unmark(turn) for turn in call]
        turns = [
            ("agent" if i % 2 == 0 else "caller", text)
            for i, (text, _) in enumerate(marked)
        ]
        for (text, wanted), found in zip(
            marked, run(turns, data["names"]), strict=True
        ):
            masked = [
                any(start <= k < end for start, end, _ in found)
                for k in range(len(text))
            ]
            for start, end, label in wanted:
                # Caught only if every letter and digit of the value is masked.
                caught = all(
                    masked[k] or not text[k].isalnum() for k in range(start, end)
                )
                count = kinds.setdefault(label, [0, 0])
                count[0] += caught
                count[1] += 1
                if not caught:
                    misses.append(f"{label}: {text[start:end]!r} in {text!r}")
            for start, end, label in found:
                if not any(start < e and s < end for s, e, _ in wanted):
                    false.append(f"{label}: {text[start:end]!r} in {text!r}")
    caught, total = sum(c for c, _ in kinds.values()), sum(n for _, n in kinds.values())
    print(f"{tool}: caught {caught} of {total}, false masks {len(false)}")
    print("  " + ", ".join(f"{kind} {c}/{n}" for kind, (c, n) in sorted(kinds.items())))
    for line in misses:
        print("  MISS ", line)
    for line in false:
        print("  FALSE", line)


def pieces(turns: Turns, words: int) -> list[Turns]:
    """The call in pieces of up to `words` words, cut between turns."""
    out: list[Turns] = [[]]
    size = 0
    for turn in turns:
        count = len(turn[1].split())
        if size + count > words:
            out.append([])
            size = 0
        out[-1].append(turn)
        size += count
    return out


def timed(tool: str) -> None:
    lines = (HERE / "hour.jsonl").read_text(encoding="utf-8").splitlines()
    turns = [(t["speaker"], t["text"]) for t in map(json.loads, lines)]
    # GLiNER cuts off text longer than its window, so it gets the call in pieces that fit.
    parts = pieces(turns, 200) if tool == "gliner" else [turns]
    start = time.perf_counter()
    run = TOOLS[tool]()
    loaded = time.perf_counter()
    for part in parts:
        run(part, [])
    done = time.perf_counter()
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (
        1024 * 1024 if sys.platform == "darwin" else 1024
    )
    print(
        f"{tool}: load {loaded - start:.2f} s, {len(parts)} piece(s) in {done - loaded:.3f} s, peak {peak:.0f} MB"
    )


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) < 2 or args[1] not in TOOLS:
        sys.exit(__doc__)
    if args[0] == "score" and len(args) <= 3:
        score(args[1], args[2] if len(args) == 3 else "calls.json")
    elif args[0] == "time" and len(args) == 2:
        timed(args[1])
    else:
        sys.exit(__doc__)
