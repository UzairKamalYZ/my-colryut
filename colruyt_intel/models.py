"""Shared value types. Money is integer cents; unit prices are tenths of a cent ("milli")
because receipts print unit prices with up to 3 decimals (0,887)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ParsedLine:
    line_no: int
    tva: str | None
    article_no: int
    raw_label: str
    qty: float
    is_weighed: bool
    unit_price_net_milli: int
    amount_cents: int
    bulk_discount_cents: int = 0
    xtra_discount_cents: int = 0
    xtra_code: str | None = None
    page: int = 1

    @property
    def list_unit_price_milli(self) -> int:
        """Unit price before the bulk discount (the printed unit price is already net of it)."""
        if not self.bulk_discount_cents or not self.qty:
            return self.unit_price_net_milli
        return round((self.amount_cents + self.bulk_discount_cents) * 10 / self.qty)


@dataclass(frozen=True)
class ParsedReceipt:
    purchased_at: datetime
    weekday_label: str
    store_name: str
    store_address: str | None
    store_code: str | None
    cashier: str | None
    lines: tuple[ParsedLine, ...]
    food_inc_cents: int
    total_merchandise_cents: int
    deposits_cents: int
    paid_cents: int
    bulk_discount_total_cents: int
    xtra_discount_total_cents: int
    payments: tuple[tuple[str, int], ...]
    pages: int
    unparsed: tuple[str, ...]

    @property
    def computed_paid_cents(self) -> int:
        return sum(l.amount_cents for l in self.lines) - sum(l.xtra_discount_cents for l in self.lines)

    @property
    def mismatch_cents(self) -> int:
        return self.paid_cents - self.computed_paid_cents
