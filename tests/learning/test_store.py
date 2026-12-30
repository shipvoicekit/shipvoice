"""The SQLite store keeps suggestions and quotes between calls."""

from __future__ import annotations

import pytest

pytest.importorskip("livekit.agents")

from shipvoice.learning import Quote, SQLiteStore, Store, Suggestion


async def test_suggestions_are_kept_with_their_quotes_newest_first(tmp_path):
    store = SQLiteStore(str(tmp_path / "learning.db"))
    assert isinstance(store, Store)
    first = await store.add(
        Suggestion("Parking?", "Behind the building.", (Quote("out back", "AJ_1"),))
    )
    second = await store.add(
        Suggestion("Hours?", "Nine to five.", (Quote("nine to five", "AJ_2"),))
    )
    assert first.id and second.id and first.id != second.id
    assert [s.question for s in await store.recent(10)] == ["Hours?", "Parking?"]

    again = await store.add_quote(first.id, Quote("behind the building", "AJ_3"))
    assert again is not None
    assert again.quotes == (
        Quote("out back", "AJ_1"),
        Quote("behind the building", "AJ_3"),
    )
    assert [s.question for s in await store.recent(1)] == ["Parking?"]


async def test_a_decision_is_kept_and_a_rejected_one_still_listed(tmp_path):
    store = SQLiteStore(f"sqlite:///{tmp_path / 'learning.db'}")
    kept = await store.add(Suggestion("Parking?", "Behind the building."))
    await store.decide(kept.id, "rejected")
    assert [(s.id, s.status) for s in await store.recent(10)] == [(kept.id, "rejected")]


async def test_a_quote_for_a_suggestion_that_is_gone_is_not_kept(tmp_path):
    store = SQLiteStore(str(tmp_path / "learning.db"))
    assert await store.add_quote("42", Quote("hi")) is None


def test_the_file_comes_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIPVOICE_LEARNING_URL", f"sqlite:///{tmp_path / 'x.db'}")
    assert SQLiteStore().path == str(tmp_path / "x.db")
