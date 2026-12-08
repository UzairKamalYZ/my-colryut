import json
from datetime import date, timedelta

import pytest

from colruyt_intel.patterns.model import Purchase, compute_pattern


def _every(start: date, days: int, n: int, qty: float = 1) -> list[Purchase]:
    return [Purchase(start + timedelta(days=days * i), qty) for i in range(n)]


def test_weekly_staple():
    # Fridays from 12/06/2026, 7 days apart
    p = compute_pattern(_every(date(2026, 6, 12), 7, 5, qty=2))
    assert p.trips == 5
    assert p.median_interval_days == 7
    assert p.iqr_days == 0
    assert p.cadence == "weekly"
    assert p.typical_qty == 2
    assert p.typical_weekday == 4  # Friday
    assert p.last_bought == date(2026, 7, 10)
    assert p.units_per_day == pytest.approx(8 / 28)


def test_one_off_has_no_rate_or_run_out():
    p = compute_pattern([Purchase(date(2026, 6, 12), 3)])
    assert p.trips == 1
    assert p.cadence == "one-off"
    assert p.median_interval_days is None
    assert p.iqr_days is None
    assert p.units_per_day is None
    assert p.runs_out_on is None
    assert p.typical_qty == 3
    assert p.last_bought == date(2026, 6, 12)
    json.dumps(p.explanation)


def test_holiday_gap_is_excluded():
    days = [date(2026, 6, 12), date(2026, 6, 19), date(2026, 8, 18), date(2026, 8, 21), date(2026, 8, 28)]
    p = compute_pattern([Purchase(d, 1) for d in days])
    assert p.cadence == "weekly"
    assert p.median_interval_days == 7
    assert p.iqr_days == 2  # gaps 3, 7, 7 → Q1 5, Q3 7
    assert p.explanation["gaps"] == [7, 3, 7]
    assert p.explanation["excluded_gaps"] == [{"from": "2026-06-19", "to": "2026-08-18", "days": 60}]
    # Consumption only over included gaps: what was bought on 19/06 lasted through the holiday,
    # so neither its qty nor the 60 days count → 3 units over 17 days.
    assert p.units_per_day == pytest.approx(3 / 17)


def test_biweekly():
    p = compute_pattern(_every(date(2026, 9, 4), 14, 4))
    assert p.cadence == "biweekly"
    assert p.median_interval_days == 14
    assert p.iqr_days == 0


def test_irregular_when_iqr_exceeds_median():
    start = date(2026, 9, 1)
    offsets = [0, 3, 6, 26, 51]  # gaps 3, 3, 20, 25 → median 11.5, IQR 18.25
    p = compute_pattern([Purchase(start + timedelta(days=o), 1) for o in offsets])
    assert p.median_interval_days == 11.5
    assert p.iqr_days == pytest.approx(18.25)
    assert p.cadence == "irregular"


def test_monthly():
    p = compute_pattern(_every(date(2026, 6, 12), 28, 4))
    assert p.cadence == "monthly"


def test_weighed_quantities_in_kg():
    # bananas: two bags weighed on the same receipt → one purchase of 1.394 + 1.343 kg
    trip = 1.394 + 1.343
    p = compute_pattern(_every(date(2026, 9, 4), 7, 3, qty=trip), unit="kg")
    assert p.trips == 3
    assert p.typical_qty == pytest.approx(2.737)
    assert p.units_per_day == pytest.approx(2.737 / 7)
    assert p.explanation["consumption"] == "5.474 kg over 14 days → 0.39 kg/day"


def test_same_day_purchases_are_one_trip():
    # two receipts on one day (e.g. a top-up after the big shop) must not create a 0-day gap
    d1, d2 = date(2026, 9, 4), date(2026, 9, 11)
    p = compute_pattern([Purchase(d1, 1.394), Purchase(d1, 1.343), Purchase(d2, 2.737)], unit="kg")
    assert p.trips == 2
    assert p.explanation["gaps"] == [7]
    assert p.typical_qty == pytest.approx(2.737)


def test_run_out_date():
    # 12 milk every 14 days → 12/14 per day → the last 12 last 14 days
    p = compute_pattern(_every(date(2026, 6, 12), 14, 3, qty=12))
    assert p.units_per_day == pytest.approx(12 / 14)
    assert p.last_bought == date(2026, 7, 10)
    assert p.runs_out_on == date(2026, 7, 24)


def test_explanation_mentions_rule():
    p = compute_pattern(_every(date(2026, 6, 12), 7, 5, qty=2))
    assert p.explanation["rule"] == "median 7 d, IQR 0 d → weekly"
    assert p.explanation["consumption"] == "8 units over 28 days → 0.29 units/day"
    assert json.loads(json.dumps(p.explanation)) == p.explanation
    irregular = compute_pattern([Purchase(date(2026, 9, 1) + timedelta(days=o), 1) for o in [0, 3, 6, 26, 51]])
    assert irregular.explanation["rule"] == "median 11.5 d, IQR 18.25 d > median → irregular"
    one = compute_pattern([Purchase(date(2026, 6, 12), 1)])
    assert one.explanation["rule"] == "1 trip → one-off"


def test_all_gaps_excluded_is_irregular_without_rate():
    p = compute_pattern([Purchase(date(2026, 6, 19), 1), Purchase(date(2026, 8, 18), 1)])
    assert p.trips == 2
    assert p.cadence == "irregular"
    assert p.median_interval_days is None
    assert p.units_per_day is None
    assert p.runs_out_on is None
