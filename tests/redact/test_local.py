"""LocalRedactor runs the WebAssembly module that ships in the wheel."""

from __future__ import annotations

import asyncio

import pytest

from shipvoice.redact import Redaction, Turn

pytest.importorskip("wasmtime")

from shipvoice.redact.local import (
    LocalRedactor,
    RedactorFailed,
    report,
    run,
)

CALL = [
    Turn("agent", "Can I get your UCI?"),
    Turn("caller", "Sure, it is 11-2233"),
    Turn("caller", "4455. I'm John Doe, call 416 555 0123 or john@example.com"),
]


def redact(turns, **options):
    names = options.pop("names", ())
    return asyncio.run(LocalRedactor(**options).redact(turns, names=names))


def test_masks_across_turns_names_phones_and_emails():
    done = redact(CALL, names=["John Doe"])
    assert [t.text for t in done.turns] == [
        "Can I get your UCI?",
        "Sure, it is [UCI]",
        "[UCI]. I'm [NAME], call [PHONE] or [EMAIL]",
    ]
    assert done.counts == {"UCI": 1, "NAME": 1, "PHONE": 1, "EMAIL": 1}


def test_spoken_sin_and_character_offsets():
    text = "é, zero four six, four five four, two eight six"
    done = redact([Turn("agent", "Your SIN please?"), Turn("caller", text)])
    assert done.turns[1].text == "é, [SIN]"
    (sin,) = done.redactions
    assert sin == Redaction(turn=1, label="SIN", start=3, end=len(text))


def test_keep_options_go_to_the_module():
    done = redact(CALL, keep_phones=True, keep_emails=True)
    assert done.turns[2].text.endswith("call 416 555 0123 or john@example.com")


def test_values_that_were_asked_for_and_addresses():
    call = [
        Turn("agent", "Expiry on the card, and the CVV?"),
        Turn("caller", "12/27 and 123. I live at 5 Main Street"),
        Turn("agent", "Date of birth?"),
        Turn("caller", "January 5th 1984"),
        Turn("agent", "Your appointment is January 12 at 3"),
    ]
    assert [t.text for t in redact(call).turns[1::2]] == [
        "[CARD_EXPIRY] and [CVV]. I live at [ADDRESS]",
        "[DATE_OF_BIRTH]",
    ]
    assert redact(call).turns[4] == call[4]
    assert redact(call, keep_addresses=True).turns[1].text.endswith("5 Main Street")


def test_tags():
    done = redact([Turn("caller", "my SIN is 046 454 286")], tags=True)
    assert done.turns[0].text == 'my SIN is <redaction type="ssn"/>'
    assert done.counts == {"SIN": 1}


def test_empty_call():
    assert redact([]).turns == []


def test_bad_input_is_a_failure_without_text():
    with pytest.raises(RedactorFailed, match="not a JSON transcript"):
        run(b'{"turns": "046 454 286"}', timeout=5, max_memory=2**28)


def test_memory_limit():
    with pytest.raises(RedactorFailed):
        run(b'{"turns": []}', timeout=5, max_memory=2**16)


def test_a_report_that_does_not_fit_is_refused():
    with pytest.raises(RedactorFailed, match="number of turns"):
        report(b'{"turns": [], "redactions": [], "counts": []}', CALL)
    with pytest.raises(RedactorFailed, match="could not be read"):
        report(b"not json", CALL)


def test_a_plain_string_is_one_name():
    done = redact([Turn("caller", "I am John Doe, I need a visa")], names="John Doe")
    assert done.turns[0].text == "I am [NAME], I need a visa"


def test_names_with_accents_and_other_scripts():
    done = redact(
        [Turn("caller", "José García-López here, or Jose Garcia, and முருகன்")],
        names=["José García-López", "முருகன்"],
    )
    assert done.turns[0].text == "[NAME] here, or [NAME] [NAME], and [NAME]"


def test_an_okay_between_groups_and_fillers_inside():
    done = redact(
        [
            Turn("agent", "Your card number?"),
            Turn("caller", "four one one one one one one one"),
            Turn("agent", "Okay."),
            Turn("caller", "one one one one, uh, one one one one"),
        ]
    )
    assert [t.text for t in done.turns] == [
        "Your card number?",
        "[CARD]",
        "Okay.",
        "[CARD]",
    ]


def test_a_lone_surrogate_keeps_the_call():
    done = redact([Turn("caller", "my SIN is 046 454 286 \ud83d")])
    assert done.turns[0].text == "my SIN is [SIN] ?"


def test_runs_free_their_memory():
    import gc
    import weakref

    from shipvoice.redact import local

    stores = []
    real = local.wasmtime.Store

    def tracked(engine):
        store = real(engine)
        stores.append(weakref.ref(store))
        return store

    local.wasmtime.Store = tracked
    try:
        for _ in range(3):
            run(b'{"turns": []}', timeout=5, max_memory=2**28)
    finally:
        local.wasmtime.Store = real
    gc.collect()
    assert [ref() for ref in stores] == [None, None, None]
