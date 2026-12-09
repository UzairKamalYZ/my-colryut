"""Relearn after new receipts: product master, trip types, and patterns of the affected articles."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Iterable

from colruyt_intel.catalog.mapping import refresh_perishable, sync_products_from_receipts
from colruyt_intel.patterns.recompute import recompute_patterns, recompute_trips


def learn(conn: sqlite3.Connection, article_nos: Iterable[int] | None, *, now: datetime | None = None) -> int:
    sync_products_from_receipts(conn)
    refresh_perishable(conn)
    recompute_trips(conn)
    return recompute_patterns(conn, set(article_nos) if article_nos is not None else None,
                              now=now or datetime.now(timezone.utc))


def articles_of_receipts(conn: sqlite3.Connection, receipt_ids: list[int]) -> set[int]:
    if not receipt_ids:
        return set()
    marks = ",".join("?" * len(receipt_ids))
    return {r[0] for r in conn.execute(
        f"select distinct article_no from receipt_lines where receipt_id in ({marks})", receipt_ids)}
