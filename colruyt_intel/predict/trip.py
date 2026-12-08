"""When is the next shopping trip, and what kind of trip will it be."""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import date, timedelta

from colruyt_intel.predict.text import WEEKDAYS
from colruyt_intel.predict.types import NextTrip, Trip

BIG_TRIP_TYPES = frozenset({"big_weekly", "biweekly"})
HABIT_WINDOW_DAYS = 8 * 7      # big trips in this window pick the shopping weekday
TRIP_TYPE_LOOKBACK = 4         # last N trips on that weekday pick the trip type
DEFAULT_TRIP_TYPE = "big_weekly"


def next_trip(trips: list[Trip], today: date) -> NextTrip:
    """The next date on the usual shopping weekday that is ≥ today and after the last trip."""
    if not trips:
        return NextTrip(day=today, trip_type=DEFAULT_TRIP_TYPE, reason="No trips yet")
    ordered = sorted(trips, key=lambda t: t.day)
    window_start = today - timedelta(days=HABIT_WINDOW_DAYS)
    basis = [t for t in ordered if t.trip_type in BIG_TRIP_TYPES and t.day >= window_start]
    label = "big trips"
    if not basis:
        basis, label = ordered, "trips"

    weekday = _most_common_recent([t.weekday for t in basis])
    earliest = max(today, ordered[-1].day + timedelta(days=1))
    day = earliest + timedelta(days=(weekday - earliest.weekday()) % 7)

    same_day = [t.trip_type for t in ordered if t.weekday == weekday][-TRIP_TYPE_LOOKBACK:]
    count = sum(1 for t in basis if t.weekday == weekday)
    reason = f"You shop on {WEEKDAYS[weekday]}s ({count} of the last {len(basis)} {label})"
    return NextTrip(day=day, trip_type=_most_common_recent(same_day), reason=reason)


def _most_common_recent[T](values: Sequence[T]) -> T:
    """Most common value; a tie goes to the one seen most recently (values are oldest first)."""
    counts = Counter(values)
    best = max(counts.values())
    return next(v for v in reversed(values) if counts[v] == best)
