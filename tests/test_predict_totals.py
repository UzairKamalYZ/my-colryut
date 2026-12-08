from datetime import date

from colruyt_intel.predict.totals import price_effect, week_totals
from colruyt_intel.predict.types import CurrentPrice, WeekTotals

TODAY = date(2026, 12, 8)  # Tuesday; ISO week runs Mon 07/12 – Sun 13/12


def price(product_id: int, price_cents: int | None) -> CurrentPrice:
    return CurrentPrice(
        product_id=product_id, price_cents=price_cents, unit_price_cents=None, unit=None,
        promo_active=False, promo_text=None, promo_end=None, source="crawl", as_of=TODAY,
        price_14d_ago_cents=None,
    )


def test_week_totals_use_iso_weeks_starting_monday():
    receipts = [
        (date(2026, 11, 29), 999),     # Sunday of the week before last: ignored
        (date(2026, 11, 30), 1_500),   # Monday last week
        (date(2026, 12, 4), 10_234),   # Friday last week
        (date(2026, 12, 7), 2_345),    # Monday this week
        (date(2026, 12, 8), 100),      # today
    ]
    assert week_totals(receipts, TODAY) == WeekTotals(this_week_cents=2_445, last_week_cents=11_734)


def test_week_totals_across_new_year():
    receipts = [(date(2026, 12, 27), 500), (date(2026, 12, 28), 700), (date(2027, 1, 1), 300)]
    assert week_totals(receipts, date(2027, 1, 1)) == WeekTotals(this_week_cents=1_000, last_week_cents=500)


def test_week_totals_empty():
    assert week_totals([], TODAY) == WeekTotals(0, 0)


def test_price_effect_is_last_weeks_basket_at_todays_prices():
    lines = [
        (1, 12, 105),      # milk 1,05 → 1,09: +48
        (2, 1.234, 199),   # bananas €/kg 1,99 → 1,89: −12.34
        (3, 2, 300),       # no current price: ignored
        (4, 1, 250),       # current price unknown: ignored
    ]
    prices = {1: price(1, 109), 2: price(2, 189), 4: price(4, None)}
    assert price_effect(lines, prices) == 36   # 48 − 12.34 = 35.66


def test_price_effect_negative_when_cheaper_now():
    assert price_effect([(1, 3, 250)], {1: price(1, 199)}) == -153
