"""Write `trips` and `product_patterns` from the receipts in the DB."""
from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterable
from datetime import date, datetime

from colruyt_intel.patterns.model import Purchase, compute_pattern
from colruyt_intel.patterns.trips import classify_trip

log = logging.getLogger(__name__)

MODEL_VERSION = "1"


def _day(purchased_at: str) -> date:
    """Calendar date of a stored naive local 'YYYY-MM-DDTHH:MM' timestamp."""
    return datetime.fromisoformat(purchased_at).date()


def recompute_trips(conn: sqlite3.Connection) -> None:
    """Type every receipt; cheap enough to redo in full after each import."""
    rows = conn.execute(
        """select r.id, r.purchased_at, r.paid_cents, count(l.id) as lines
           from receipts r left join receipt_lines l on l.receipt_id = r.id
           group by r.id order by r.purchased_at, r.id"""
    ).fetchall()
    prev_big: date | None = None
    typed: list[tuple[int, str, int]] = []
    for r in rows:
        day = _day(r["purchased_at"])
        trip_type = classify_trip(r["lines"], r["paid_cents"], (day - prev_big).days if prev_big else None)
        if trip_type != "top_up":
            prev_big = day
        typed.append((r["id"], trip_type, r["paid_cents"]))
    with conn:
        conn.executemany(
            """insert into trips (receipt_id, trip_type, basket_cents) values (?, ?, ?)
               on conflict(receipt_id) do update set trip_type = excluded.trip_type,
               basket_cents = excluded.basket_cents""",
            typed,
        )
    log.info("Typed %d trips", len(typed))


def recompute_patterns(
    conn: sqlite3.Connection, article_nos: Iterable[int] | None = None, *, now: datetime
) -> int:
    """Recompute `product_patterns` for the given articles (None = all) that exist in `products`.
    Returns the number of rows written."""
    products = conn.execute("select id, article_no from products").fetchall()
    if article_nos is not None:
        wanted = set(article_nos)
        products = [p for p in products if p["article_no"] in wanted]
    stamp = now.isoformat(timespec="seconds")

    rows: list[tuple] = []
    for product in products:
        purchases, weighed = _purchases(conn, product["article_no"])
        if not purchases:
            continue
        p = compute_pattern(purchases, unit="kg" if weighed else "units")
        rows.append((
            product["id"], p.trips, p.median_interval_days, p.iqr_days, p.cadence, p.typical_qty,
            p.typical_weekday, p.units_per_day, p.last_bought.isoformat(),
            p.runs_out_on.isoformat() if p.runs_out_on else None,
            json.dumps(p.explanation, ensure_ascii=False), MODEL_VERSION, stamp,
        ))
    with conn:
        conn.executemany(
            """insert or replace into product_patterns (product_id, trips, median_interval_days, iqr_days,
               cadence, typical_qty, typical_weekday, units_per_day, last_bought, runs_out_on, explanation,
               model_version, recomputed_at) values (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
    log.info("Recomputed %d product pattern(s)", len(rows))
    return len(rows)


def _purchases(conn: sqlite3.Connection, article_no: int) -> tuple[list[Purchase], bool]:
    """One Purchase per receipt (bags/lines of the same article summed); weighed if any line was."""
    rows = conn.execute(
        """select r.purchased_at, sum(l.qty) as qty, max(l.is_weighed) as weighed
           from receipt_lines l join receipts r on r.id = l.receipt_id
           where l.article_no = ? group by r.id order by r.purchased_at""",
        (article_no,),
    ).fetchall()
    return [Purchase(_day(r["purchased_at"]), r["qty"]) for r in rows], any(r["weighed"] for r in rows)
