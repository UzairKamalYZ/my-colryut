"""Tiny helpers that put rows straight into a test DB."""
from __future__ import annotations

import sqlite3


def add_product(conn: sqlite3.Connection, article_no: int, name: str = "x", *, tech: str | None = None,
                status: str = "auto", perishable: int | None = 0, cadence: str | None = None,
                trips: int = 5) -> int:
    with conn:
        cur = conn.execute(
            """insert into products (article_no, name, technical_article_no, mapping_status, is_perishable)
               values (?, ?, ?, ?, ?)""",
            (article_no, name, tech, status, perishable),
        )
        if cadence is not None:
            conn.execute(
                """insert into product_patterns (product_id, trips, cadence, model_version, recomputed_at)
                   values (?, ?, ?, 'test', '2026-12-01T00:00:00+00:00')""",
                (cur.lastrowid, trips, cadence),
            )
    return cur.lastrowid


_receipts = 0


def add_receipt_line(conn: sqlite3.Connection, article_no: int, purchased_at: str, list_unit_price_milli: int,
                     *, qty: float = 1.0, weighed: bool = False) -> None:
    global _receipts
    _receipts += 1
    with conn:
        rid = conn.execute(
            """insert into receipts (file_sha256, natural_key, purchased_at, store_name, total_merchandise_cents,
               paid_cents, status, parser_version, imported_at)
               values (?, ?, ?, 'CADI', 0, 0, 'ok', 't', '2026-12-01T00:00:00+00:00')""",
            (f"sha{_receipts}", f"nk{_receipts}", purchased_at),
        ).lastrowid
        conn.execute(
            """insert into receipt_lines (receipt_id, line_no, article_no, raw_label, qty, is_weighed,
               unit_price_net_milli, list_unit_price_milli, amount_cents)
               values (?, 1, ?, 'x', ?, ?, ?, ?, 0)""",
            (rid, article_no, qty, int(weighed), list_unit_price_milli, list_unit_price_milli),
        )


def add_snapshot(conn: sqlite3.Connection, tech: str, day: str, price: int | None, *, unit_price: int | None = None,
                 unit: str | None = None, promo: bool = False, promo_text: str | None = None,
                 promo_end: str | None = None, product_id: int | None = None, place_id: int = 474,
                 crawled_at: str | None = None) -> None:
    with conn:
        conn.execute(
            """insert into price_snapshots (product_id, technical_article_no, place_id, price_cents,
               unit_price_cents, unit, promo_active, promo_text, promo_end, crawled_at, crawl_day)
               values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (product_id, tech, place_id, price, unit_price, unit, int(promo), promo_text, promo_end,
             crawled_at or f"{day}T02:00:00+00:00", day),
        )


def add_change(conn: sqlite3.Connection, tech: str, changed_at: str, old: int, new: int,
               product_id: int | None = None) -> None:
    with conn:
        conn.execute(
            """insert into price_changes (product_id, technical_article_no, field, old_value, new_value,
               delta_cents, delta_pct, changed_at) values (?, ?, 'price', ?, ?, ?, ?, ?)""",
            (product_id, tech, str(old), str(new), new - old, round((new - old) / old * 100, 2), changed_at),
        )
