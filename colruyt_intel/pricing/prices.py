"""Current price per product (latest crawl snapshot, else last receipt price) and pack-size variants.

The value types are shared contracts for the prediction engine; the query functions are added by
the crawler track.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal


@dataclass(frozen=True)
class CurrentPrice:
    product_id: int
    price_cents: int | None          # per piece, or per kg for weighed products
    unit_price_cents: int | None     # per measurement unit (€/kg, €/L), as Colruyt shows it
    unit: str | None
    promo_active: bool
    promo_text: str | None
    promo_end: date | None
    source: Literal["crawl", "receipt"]
    as_of: date
    price_14d_ago_cents: int | None


@dataclass(frozen=True)
class VariantPrice:
    technical_article_no: str
    name: str
    content: str | None
    unit_size: float | None          # size in `unit` (e.g. 2.0 for "2L"), None if unknown
    unit: str | None
    price_cents: int
    unit_price_cents: int | None
