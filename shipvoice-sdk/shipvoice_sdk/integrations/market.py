"""A marketplace of paid tools an integration may offer (clean-Core step 7):
one account, a balance, a catalog of tools, and one tool called at a time
under a price cap that says what it cost.

The host keeps everything that is the client's choice: which tools are on,
the caps per call and per day, the log of every call, and what each answer
is used for. The plugin reaches its vendor and maps a few common uses (an X
profile, a company, people) to its own tools, so the host never names one.

The HTTP client is the one the host lends ('Context.http', an
httpx.AsyncClient). The SDK names it for type checking only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from shipvoice_sdk.integrations.crm import Session

if TYPE_CHECKING:
    import httpx

# The common uses a market may serve, what each is given, and what read()
# gives back for it (a dict, a list of dicts, or None for a miss):
# X_PROFILE, given {"username"}: one {"name", "bio", "url", "location", "followers"}.
X_PROFILE = "x_profile"
# COMPANY, given {"domain"}: one {"name", "industry", "employees", "description"}.
COMPANY = "company"
# PEOPLE, given any of {"q", "title", "company_domain", "full_name",
# "location", "limit"}: a list of person rows (below).
PEOPLE = "people"
# PERSON, given {"linkedin_url"}: one person row.
PERSON = "person"
# SIMILAR_COMPANIES, given {"domain"}: a list of {"name", "domain"}.
SIMILAR_COMPANIES = "similar_companies"
# WORK_EMAIL, given {"linkedin_url"}: one {"email"}.
WORK_EMAIL = "work_email"
# A person row: any of "name", "title", "company", "company_domain",
# "location", "linkedin_url", "email", "website", "seniority".
USES = (X_PROFILE, COMPANY, PEOPLE, PERSON, SIMILAR_COMPANIES, WORK_EMAIL)


class CatalogUnreachable(Exception):
    """The catalog could not be read. The message says why, in words."""


@dataclass(frozen=True)
class MarketTool:
    """One tool in the catalog, with its price when the market lists one."""

    id: str
    name: str
    provider: str = ""
    price_usd: float | None = None
    per: str = ""
    summary: str = ""
    category: str = "Other"


@dataclass(frozen=True)
class Paid:
    """One call's outcome. found is False for a miss or a refusal, and note
    says why in words; cost_usd is what the account was charged, refused or
    not; served_by names who answered when the market routes a call."""

    found: bool
    output: Any = None
    cost_usd: float = 0.0
    served_by: str | None = None
    note: str | None = None


@runtime_checkable
class Market(Protocol):
    """Paid tools in one connected account."""

    # Each common use the market serves, and the tool that serves it.
    uses: Mapping[str, str]

    async def open(
        self, client: httpx.AsyncClient, values: Mapping[str, str]
    ) -> Session: ...

    async def catalog(self, client: httpx.AsyncClient) -> list[MarketTool]:
        """Every tool, read without the account. Raises CatalogUnreachable."""
        ...

    async def balance(self, client: httpx.AsyncClient, s: Session) -> float | None:
        """The account's balance in US dollars, or None when it cannot say."""
        ...

    async def call(
        self,
        client: httpx.AsyncClient,
        s: Session,
        tool: str,
        given: Mapping[str, Any],
        *,
        max_usd: float,
        label: str = "",
    ) -> Paid:
        """One tool, refused by the market past max_usd. label tags the
        call on the market's side where it keeps one."""
        ...

    def read(self, use: str, output: Any) -> Any:
        """The output of the tool serving 'use', in that use's plain fields."""
        ...
