"""PriceSource contract: anything that can map article numbers and fetch store prices."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol, Sequence


@dataclass(frozen=True)
class CatalogHit:
    technical_article_no: str
    commercial_article_no: str | None
    name: str
    content: str | None
    measurement_unit: str | None
    is_weighed: bool


@dataclass(frozen=True)
class PriceQuote:
    technical_article_no: str
    price_cents: int | None
    unit_price_cents: int | None
    unit: str | None
    promo_active: bool
    promo_text: str | None
    promo_end: date | None
    available: bool


class SourceBlocked(Exception):
    """The source refused us (403/405/429/456, bot page). Stop the run and back off."""

    def __init__(self, status: int, retry_after: int | None = None, detail: str = "") -> None:
        super().__init__(f"blocked with HTTP {status}: {detail}".strip(": "))
        self.status = status
        self.retry_after = retry_after


class PriceSource(Protocol):
    name: str

    def lookup_article(self, article_no: int) -> list[CatalogHit]: ...

    def fetch_prices(self, technical_article_nos: Sequence[str]) -> list[PriceQuote]: ...
