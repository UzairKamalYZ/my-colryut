"""Explainable per-product shopping pattern (spec §7): cadence, consumption, run-out date.

Pure functions: no DB, no clock. Gaps are counted in calendar days between purchase dates.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median, quantiles


@dataclass(frozen=True)
class Purchase:
    """One trip's purchase of an article (same-article lines on one receipt already summed)."""
    day: date
    qty: float


@dataclass(frozen=True)
class Pattern:
    trips: int
    median_interval_days: float | None
    iqr_days: float | None
    cadence: str
    typical_qty: float
    typical_weekday: int
    units_per_day: float | None
    last_bought: date
    runs_out_on: date | None
    explanation: dict


@dataclass(frozen=True)
class _Gap:
    start: Purchase
    end: Purchase

    @property
    def days(self) -> int:
        return (self.end.day - self.start.day).days


def compute_pattern(purchases: list[Purchase], *, holiday_gap_days: int = 35, unit: str = "units") -> Pattern:
    """Pattern of one product from its purchases (any order).

    Purchases on the same calendar day count as one trip (quantities summed). Gaps longer than
    `holiday_gap_days` are excluded from cadence and consumption and listed in the explanation.
    `unit` ("units" or "kg" for weighed articles) is only used in the explanation text.
    """
    if not purchases:
        raise ValueError("compute_pattern needs at least one purchase")
    trips = _merge_same_day(purchases)
    gaps = [_Gap(a, b) for a, b in zip(trips, trips[1:])]
    included = [g for g in gaps if g.days <= holiday_gap_days]
    excluded = [g for g in gaps if g.days > holiday_gap_days]
    lengths = [g.days for g in included]

    med = median(lengths) if lengths else None
    iqr = _iqr(lengths) if lengths else None
    cadence = _cadence(len(trips), med, iqr)
    # Consumption: what was bought at the start of each included gap was used up over that gap.
    # A purchase followed by an excluded (holiday) gap says nothing about the rate.
    consumed = round(sum(g.start.qty for g in included), 3)
    covered = sum(lengths)
    rate = consumed / covered if covered else None
    last = trips[-1]
    runs_out_on = None
    if rate:
        # round before ceil so float noise (14.000000000000002) doesn't add a day
        runs_out_on = last.day + timedelta(days=math.ceil(round(last.qty / rate, 6)))

    explanation: dict = {
        "gaps": lengths,
        "excluded_gaps": [
            {"from": g.start.day.isoformat(), "to": g.end.day.isoformat(), "days": g.days} for g in excluded
        ],
        "rule": _rule_text(len(trips), med, iqr, cadence, holiday_gap_days),
        "consumption": (
            f"{consumed:g} {unit} over {covered} days → {rate:.2f} {unit}/day" if rate is not None
            else "not enough trips to estimate consumption"
        ),
    }
    if runs_out_on is not None:
        explanation["run_out"] = (
            f"{last.qty:g} {unit} bought on {last.day.isoformat()} last "
            f"{(runs_out_on - last.day).days} days → {runs_out_on.isoformat()}"
        )

    return Pattern(
        trips=len(trips),
        median_interval_days=med,
        iqr_days=iqr,
        cadence=cadence,
        typical_qty=median(p.qty for p in trips),
        typical_weekday=_typical_weekday(trips),
        units_per_day=rate,
        last_bought=last.day,
        runs_out_on=runs_out_on,
        explanation=explanation,
    )


def _merge_same_day(purchases: list[Purchase]) -> list[Purchase]:
    by_day: dict[date, float] = {}
    for p in purchases:
        by_day[p.day] = by_day.get(p.day, 0) + p.qty
    return [Purchase(d, round(q, 3)) for d, q in sorted(by_day.items())]


def _typical_weekday(trips: list[Purchase]) -> int:
    """Most common weekday (0 = Monday); a tie goes to the weekday of the most recent trip."""
    counts = Counter(p.day.weekday() for p in trips)
    best = max(counts.values())
    return next(p.day.weekday() for p in reversed(trips) if counts[p.day.weekday()] == best)


def _rule_text(trips: int, med: float | None, iqr: float | None, cadence: str, holiday_gap_days: int) -> str:
    if trips == 1:
        return "1 trip → one-off"
    if med is None or iqr is None:
        return f"no gap of {holiday_gap_days} days or less → {cadence}"
    if iqr > med:
        return f"median {med:g} d, IQR {iqr:g} d > median → {cadence}"
    return f"median {med:g} d, IQR {iqr:g} d → {cadence}"


def _iqr(lengths: list[int]) -> float:
    if len(lengths) < 2:
        return 0
    q1, _, q3 = quantiles(lengths, n=4, method="inclusive")
    return q3 - q1


def _cadence(trips: int, med: float | None, iqr: float | None) -> str:
    if trips == 1:
        return "one-off"
    if med is None or iqr is None or iqr > med:
        return "irregular"
    if med < 10:
        return "weekly"
    if med < 19:
        return "biweekly"
    if med <= 40:
        return "monthly"
    return "irregular"
