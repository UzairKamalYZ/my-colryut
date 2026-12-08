"""When the nightly crawl runs: at fixed local times of day (COLRUYT_RUN_AT, e.g. "03:00") in
COLRUYT_TIMEZONE. Ported from uk-agents' property_crawler/schedule.py (fixed-times mode only).

All returned datetimes are UTC; pass timezone-aware datetimes in.
"""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta, timezone
from typing import Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def parse_run_at(run_at: Sequence[str]) -> list[time]:
    """("13:00", "03:00") -> [03:00, 13:00], sorted and without repeats. Raises ValueError on a bad entry."""
    times: set[time] = set()
    for part in (p.strip() for p in run_at):
        match = _TIME.match(part)
        if not match:
            raise ValueError(f"COLRUYT_RUN_AT: {part!r} is not a time like 03:00")
        times.add(time(int(match.group(1)), int(match.group(2))))
    if not times:
        raise ValueError("COLRUYT_RUN_AT: no run time given")
    return sorted(times)


def _zone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"COLRUYT_TIMEZONE: unknown time zone {tz!r}") from exc


def _slots_around(now: datetime, run_at: Sequence[str], tz: str) -> list[datetime]:
    """Every run slot yesterday, today and tomorrow (local days), in UTC, sorted."""
    zone = _zone(tz)
    times = parse_run_at(run_at)
    local = now.astimezone(zone)
    days = [local.date() + timedelta(days=d) for d in (-1, 0, 1)]
    return sorted(datetime.combine(day, t, tzinfo=zone).astimezone(timezone.utc) for day in days for t in times)


def next_run(now: datetime, run_at: Sequence[str], tz: str) -> datetime:
    """The first slot strictly after now."""
    return next(s for s in _slots_around(now, run_at, tz) if s > now)


def previous_slot(now: datetime, run_at: Sequence[str], tz: str) -> datetime:
    """The latest slot at or before now."""
    return [s for s in _slots_around(now, run_at, tz) if s <= now][-1]


def missed_run(last_started: datetime | None, now: datetime, run_at: Sequence[str], tz: str) -> bool:
    """True when it never ran, or the latest slot passed without a run (restart, deploy): catch up now."""
    return last_started is None or last_started < previous_slot(now, run_at, tz)
