"""'shipvoice-sdk learning': the review in a terminal."""

from __future__ import annotations

import pytest

pytest.importorskip("livekit.agents")

from shipvoice.learning import Quote, SQLiteStore, Suggestion, review
from shipvoice.sdk.cli import main


async def run(store, *typed, **kwargs):
    typed, said = list(typed), []
    await review(store, ask=lambda _: typed.pop(0), say=said.append, **kwargs)
    assert typed == []
    return "\n".join(said)


@pytest.fixture
async def store(tmp_path):
    kept = SQLiteStore(str(tmp_path / "learning.db"))
    asked = Quote("is there parking", "AJ_1", "caller")
    await kept.add(Suggestion("Parking?", "", (asked,), status="unanswered"))
    await kept.add(Suggestion("Hours?", "Nine to five.", (Quote("nine to five"),)))
    return kept


async def test_an_answer_is_approved_and_a_missing_one_typed_in(store):
    said = await run(store, "a", "Free, out back.")
    assert 'Caller: "is there parking"' in said and "next call" in said
    kept = await store.recent(10, "approved")
    assert {s.question: s.answer for s in kept} == {
        "Hours?": "Nine to five.",
        "Parking?": "Free, out back.",
    }


async def test_edit_reject_skip_and_a_key_it_does_not_know(store):
    await run(store, "x", "e", "Nine to six.", "")
    [hours] = await store.recent(10, "approved")
    assert hours.answer == "Nine to six."
    await run(store, "r")  # the skipped one is asked again
    assert [s.question for s in await store.recent(10, "rejected")] == ["Parking?"]
    assert "Nothing is waiting" in await run(store)
    await run(store, "e", "Nine to seven.", approved=True)
    assert (await store.recent(10, "approved"))[0].answer == "Nine to seven."
    await run(store, "r", approved=True)
    assert await store.recent(10, "approved") == []


async def test_q_stops_and_a_callers_words_cannot_drive_the_terminal(tmp_path):
    kept = SQLiteStore(str(tmp_path / "learning.db"))
    await kept.add(Suggestion("Hi\x1b[2J?", "Yes\r\nno", (Quote("\x1b]0;x\x07"),)))
    said = await run(kept, "q")
    assert "\x1b" not in said and "\x07" not in said and "Yes no" in said


def test_the_command_says_where_to_look_when_there_is_no_file(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("SHIPVOICE_LEARNING_URL", str(tmp_path / "none.db"))
    assert main(["learning"]) == 1
    assert "SHIPVOICE_LEARNING_URL" in capsys.readouterr().err
    assert not (tmp_path / "none.db").exists()


def test_a_database_that_is_down_does_not_print_its_url(monkeypatch, capsys):
    monkeypatch.setenv(
        "SHIPVOICE_LEARNING_URL", "postgresql://kai:secret@127.0.0.1:1/x"
    )
    assert main(["learning"]) == 1
    said = capsys.readouterr()
    assert "secret" not in said.err + said.out


async def test_a_letter_out_of_habit_is_not_an_answer(store):
    await run(store, "a", "a", "")  # hours approved, then parking is skipped
    assert [s.question for s in await store.recent(10, "unanswered")] == ["Parking?"]


async def test_a_mask_typed_back_is_not_approved_and_rejecting_teaches_nothing(store):
    said = await run(store, "r", "At [ADDRESS].")
    assert "Not approved" in said and "next call" not in said
    assert await store.recent(10, "approved") == []


@pytest.mark.parametrize(
    "typed, status, answer",
    [
        (["a"], "approved", "Five dollars."),
        (["k"], "approved", "Free."),
        (["e", "Six dollars."], "approved", "Six dollars."),
        (["r"], "rejected", "Free."),
    ],
)
async def test_a_changed_answer_comes_back_with_both(tmp_path, typed, status, answer):
    kept = SQLiteStore(str(tmp_path / "learning.db"))
    one = await kept.add(Suggestion("Parking?", "Free."))
    await kept.decide(one.id, "approved")
    await kept.add_quote(one.id, Quote("five now", "AJ_2"), "Five dollars.")
    said = await run(kept, *typed)
    assert "Your agent says: Free." in said and "New answer: Five dollars." in said
    [now] = await kept.recent(10)
    assert (now.status, now.answer, now.newer) == (status, answer, "")
    assert "Nothing is waiting" in await run(kept)
