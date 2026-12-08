"""Persisted backoff per source: 60 min, doubling on each block, capped at 24 h.

A Retry-After from the server is honoured when it asks for longer than our own backoff.
Pass timezone-aware datetimes; they are stored as ISO strings in `source_backoff`.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

BASE_BACKOFF = timedelta(minutes=60)
MAX_BACKOFF = timedelta(hours=24)


def blocked_until(conn: sqlite3.Connection, source: str) -> datetime | None:
    row = conn.execute("select blocked_until from source_backoff where source = ?", (source,)).fetchone()
    if row is None or row[0] is None:
        return None
    return datetime.fromisoformat(row[0])


def record_block(
    conn: sqlite3.Connection, source: str, status: int, retry_after: int | None, now: datetime
) -> datetime:
    row = conn.execute("select level from source_backoff where source = ?", (source,)).fetchone()
    level = (row[0] if row else 0) + 1
    wait = min(BASE_BACKOFF * 2 ** (level - 1), MAX_BACKOFF)
    if retry_after is not None:
        wait = max(wait, timedelta(seconds=retry_after))
    until = now + wait
    with conn:
        conn.execute(
            """insert into source_backoff (source, blocked_until, level, last_status) values (?, ?, ?, ?)
               on conflict(source) do update set blocked_until = excluded.blocked_until,
               level = excluded.level, last_status = excluded.last_status""",
            (source, until.isoformat(), level, status),
        )
    log.warning("%s blocked us (HTTP %s); backing off until %s (level %d)", source, status, until, level)
    return until


def clear(conn: sqlite3.Connection, source: str) -> None:
    with conn:
        conn.execute("delete from source_backoff where source = ?", (source,))
