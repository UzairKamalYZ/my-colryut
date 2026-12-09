"""Dashboard comparisons: week totals and the price effect on last week's basket."""
from __future__ import annotations

from datetime import date, timedelta

from colruyt_intel.predict.basket import round_cents
from colruyt_intel.predict.types import CurrentPrice, WeekTotals


def week_totals(receipts: list[tuple[date, int]], today: date) -> WeekTotals:
    """Paid totals of today's ISO week and the week before (Monday start)."""
    this_monday = today - timedelta(days=today.weekday())
    last_monday = this_monday - timedelta(days=7)
    next_monday = this_monday + timedelta(days=7)
    return WeekTotals(
        this_week_cents=sum(c for d, c in receipts if this_monday <= d < next_monday),
        last_week_cents=sum(c for d, c in receipts if last_monday <= d < this_monday),
    )


def price_effect(last_week_lines: list[tuple[int, float, int]], prices: dict[int, CurrentPrice]) -> int:
    """Cents last week's basket would cost more (positive) or less at today's prices.

    Rows are (product_id, qty, list_unit_price_cents); rows without a current price are left out.
    """
    total = 0.0
    for product_id, qty, then_cents in last_week_lines:
        current = prices.get(product_id)
        if current is None or current.price_cents is None:
            continue
        total += qty * (current.price_cents - then_cents)
    return round_cents(total)
