"""Value types of the prediction engine (shared contract with the API)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from colruyt_intel.pricing.prices import CurrentPrice, VariantPrice

__all__ = [
    "Advice", "Basket", "BasketItem", "CurrentPrice", "NextTrip", "ProductState", "Trip",
    "VariantPrice", "WeekTotals",
]


@dataclass(frozen=True)
class ProductState:
    """A product with its learned pattern (see patterns/model.py)."""
    product_id: int
    article_no: int
    name: str
    is_weighed: bool
    is_perishable: bool | None
    is_frozen: bool | None
    cadence: str
    trips: int
    median_interval_days: float | None
    iqr_days: float | None
    typical_qty: float | None
    units_per_day: float | None      # pieces per day, or kg per day for weighed products
    last_bought: date
    runs_out_on: date | None
    content: str | None              # own pack size, e.g. "1L"


@dataclass(frozen=True)
class Trip:
    day: date
    weekday: int                     # 0 = Monday
    trip_type: str                   # big_weekly | biweekly | top_up
    paid_cents: int


@dataclass(frozen=True)
class NextTrip:
    day: date
    trip_type: str
    reason: str


@dataclass(frozen=True)
class BasketItem:
    product_id: int
    name: str
    qty: float
    unit: Literal["pc", "kg"]
    unit_price_cents: int | None     # per piece, or per kg for weighed products
    cost_cents: int | None
    price_source: str                # "crawl" | "receipt" | "none"
    reason: str


@dataclass(frozen=True)
class Basket:
    items: list[BasketItem]
    total_cents: int                 # sum of the known costs


@dataclass(frozen=True)
class WeekTotals:
    this_week_cents: int
    last_week_cents: int


@dataclass(frozen=True)
class Advice:
    kind: Literal["buy_now", "delay", "bulk"]
    product_id: int
    name: str
    reason: str
    saving_cents: int
    confidence: Literal["high", "medium", "low"]
    detail: dict = field(default_factory=dict)
