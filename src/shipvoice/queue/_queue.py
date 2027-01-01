"""The queue, defined once where your backend runs."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Literal

from ._dialer import Dialer, dialer_from_env
from ._hours import Hours, check_patterns
from ._store import Rules, Said, Store, open_store

if TYPE_CHECKING:
    from fastapi import APIRouter

Outcome = Literal[
    "seated", "hung_up", "timed_out", "full", "replaced", "callback", "closed"
]

_FROM_ENV: Dialer = lambda booked: None  # type: ignore[assignment, return-value]  # noqa: E731


def position_in_line(position: int) -> str:
    return f"You are number {position} in line."


class Queue:
    """A line of callers for a fixed number of seats, kept and decided by your backend.

    ``seats`` is how many callers the AI talks to at once, over every agent server.
    ``max_waiting`` turns away a caller who would be further back than that, and
    ``max_wait`` (seconds) ends a wait: the agent's ``QueueTask`` then gives False with
    ``outcome`` "full" or "timed_out", and the caller still on the line.

    ``offer_callback_after`` (seconds) offers a waiting caller a callback that keeps
    their place: "press 1". It is only offered when there is a ``dialer``; by default
    that is LiveKit's outbound trunk in SHIPVOICE_QUEUE_SIP_TRUNK, sending the agent
    named in SHIPVOICE_QUEUE_AGENT. With neither set, there is no offer.

    ``db`` is where the records live: ``postgresql://...`` for several workers, or
    ``sqlite:///...``; by default SHIPVOICE_QUEUE_DB, or a file on this machine.
    ``announce`` turns a place in line into the sentence a held caller hears, at most
    every ``announce_every`` seconds and only when it changes.

    ``hours`` (``Hours``) closes the line outside them: a caller who calls then hears
    ``closed_text`` and, with a dialer, may press 1 for a callback that rings once it
    opens. Callers already waiting at closing time are still served. ``blocked_numbers``
    are numbers a callback never rings, such as your own lines: whole E.164 numbers, or
    prefixes ending in "*". Both can change while it runs, by PATCH /queue/rules.
    ``callback_tries`` is how many times a callback rings before it counts as missed,
    ``callback_retry_after`` seconds apart. A callback rings only numbers in
    ``callback_countries`` (country codes; North America by default), so a number
    keyed in as "00882..." is refused. Ended calls, finished callbacks and sent events
    are deleted after ``keep_for`` seconds. These rules are written to the database
    the first time the queue starts; after that the stored ones win, so a restart
    keeps what PATCH /queue/rules changed.
    """

    def __init__(
        self,
        name: str,
        *,
        seats: int,
        max_waiting: int | None = None,
        max_wait: float | None = None,
        offer_callback_after: float | None = 180.0,
        dialer: Dialer | None = _FROM_ENV,
        db: str | None = None,
        announce: Callable[[int], str] = position_in_line,
        offer_text: str = Said.offer,
        announce_every: float = 20.0,
        hours: Hours | None = None,
        blocked_numbers: Iterable[str] = (),
        closed_text: Callable[[str], str] | None = None,
        closed_offer_text: Callable[[str], str] | None = None,
        callback_tries: int = 2,
        callback_retry_after: float = 600.0,
        callback_countries: Iterable[str] = ("1",),
        keep_for: float = 7 * 86400.0,
    ) -> None:
        if not name or seats < 0:
            raise ValueError("A queue needs a name and a number of seats.")
        if callback_tries < 1:
            raise ValueError("A callback rings at least once: callback_tries >= 1.")
        countries = tuple(callback_countries)
        if not countries or not all(
            c.isdigit() and 1 <= len(c) <= 3 for c in countries
        ):
            raise ValueError(
                'callback_countries are country codes such as "1" or "44".'
            )
        self.name = name
        self.dialer = dialer_from_env() if dialer is _FROM_ENV else dialer
        self.rules = Rules(
            seats=seats,
            max_waiting=max_waiting,
            max_wait=max_wait,
            # No way to call back: no promise to.
            offer_callback_after=offer_callback_after if self.dialer else None,
            announce_every=announce_every,
            hours=hours,
            blocked_numbers=check_patterns(blocked_numbers),
            callback_tries=callback_tries,
            callback_retry_s=callback_retry_after,
            callback_countries=countries,
            keep_s=keep_for,
        )
        # With a dialer the offer can be turned on later, by PATCH /queue/rules.
        self.offers_callbacks = self.dialer is not None
        self.db = db
        self.said = Said(position=announce, offer=offer_text)
        if closed_text:
            self.said.closed = closed_text
        if closed_offer_text:
            self.said.closed_offer = closed_offer_text

    def open_store(self) -> Store:
        return open_store(self.name, self.rules, self.db, self.said)

    def router(self, *, token: str | None = None) -> APIRouter:
        """The queue's API for a FastAPI app of yours, with its own lifespan.

        ``app.include_router(queue.router())``: your app's lifespan stays as it is.
        See ``shipvoice.queue._server`` for the routes.
        """
        from ._server import router

        return router(self, token=token)
