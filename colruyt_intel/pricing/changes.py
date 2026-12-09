"""Price and promo change detection against the last known snapshot (spec §6: price_changes are kept forever).

The baseline is the most recent stored snapshot for the same article and store: today's when the crawl
runs again on the same day, otherwise the latest earlier day. So a second run on the same night records
nothing unless the price really moved since the first run.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from colruyt_intel.pricing.source import PriceQuote


def last_snapshot(conn: sqlite3.Connection, tech: str, place_id: int) -> tuple[int | None, bool] | None:
    """(price_cents, promo_active) of the latest snapshot, or None when there is none."""
    row = conn.execute(
        """select price_cents, promo_active from price_snapshots
           where technical_article_no = ? and place_id = ? and crawl_day is not null
           order by crawl_day desc, crawled_at desc limit 1""",
        (tech, place_id),
    ).fetchone()
    return None if row is None else (row[0], bool(row[1]))


def record_changes(conn: sqlite3.Connection, product_id: int | None, before: tuple[int | None, bool] | None,
                   after: PriceQuote, *, now: datetime) -> int:
    """Insert a `price` and/or `promo` change row; returns how many were written. Call inside a transaction."""
    if before is None:
        return 0
    old_price, old_promo = before
    changed_at = now.isoformat(timespec="seconds")
    written = 0
    if old_price is not None and after.price_cents is not None and old_price != after.price_cents:
        delta = after.price_cents - old_price
        pct = round(delta / old_price * 100, 2) if old_price else None
        conn.execute(
            """insert into price_changes (product_id, technical_article_no, field, old_value, new_value,
               delta_cents, delta_pct, changed_at) values (?, ?, 'price', ?, ?, ?, ?, ?)""",
            (product_id, after.technical_article_no, str(old_price), str(after.price_cents), delta, pct, changed_at),
        )
        written += 1
    if old_promo != after.promo_active:
        new_value = "on" if after.promo_active else "off"
        if after.promo_active and after.promo_text:
            new_value = f"on: {after.promo_text}"
        conn.execute(
            """insert into price_changes (product_id, technical_article_no, field, old_value, new_value,
               changed_at) values (?, ?, 'promo', ?, ?, ?)""",
            (product_id, after.technical_article_no, "on" if old_promo else "off", new_value, changed_at),
        )
        written += 1
    return written
