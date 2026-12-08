"""Rule-based trip typing (spec §7). Real data: top-ups have 5–14 lines, big shops 29–51."""
from __future__ import annotations

TOP_UP_MAX_LINES = 19
BIWEEKLY_DAYS = range(10, 19)  # 10–18 calendar days since the previous big shop


def classify_trip(lines: int, paid_cents: int, days_since_prev_big: int | None) -> str:
    """`top_up` under 20 lines; a big shop 10–18 days after the previous one is `biweekly`,
    any other big shop `big_weekly`. `paid_cents` is accepted for the spec's spend signal but
    the line count separates the two clusters on its own."""
    if lines <= TOP_UP_MAX_LINES:
        return "top_up"
    if days_since_prev_big is not None and days_since_prev_big in BIWEEKLY_DAYS:
        return "biweekly"
    return "big_weekly"
