"""Retention: price snapshots for COLRUYT_SNAPSHOT_RETENTION_DAYS, crawl runs for 90 days.

price_changes are kept forever. Timestamps are UTC ISO strings with the same offset, so they
compare correctly as text.
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

RUNS_DAYS = 90


def purge(conn: sqlite3.Connection, *, now: datetime, snapshot_days: int, runs_days: int = RUNS_DAYS) -> tuple[int, int]:
    """Delete snapshots and crawl runs (with their site rows) older than the cut-offs. Returns (snapshots, runs)."""
    now = now.astimezone(timezone.utc)
    snap_cutoff = (now - timedelta(days=snapshot_days)).isoformat(timespec="seconds")
    runs_cutoff = (now - timedelta(days=runs_days)).isoformat(timespec="seconds")
    with conn:
        snapshots = conn.execute("delete from price_snapshots where crawled_at < ?", (snap_cutoff,)).rowcount
        conn.execute(
            "delete from crawl_run_sites where run_id in (select id from crawl_runs where started_at < ?)",
            (runs_cutoff,),
        )
        runs = conn.execute("delete from crawl_runs where started_at < ?", (runs_cutoff,)).rowcount
    log.info("Retention: removed %d snapshots older than %d days and %d runs older than %d days",
             snapshots, snapshot_days, runs, runs_days)
    return snapshots, runs
