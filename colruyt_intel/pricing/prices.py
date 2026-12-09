"""Current price per product (latest crawl snapshot, else last receipt price) and pack-size variants.

The value types are shared contracts for the prediction engine. Snapshots are linked to products by
technical article number, so a remapped product picks up the right prices at once.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

FRESH_DAYS = 3                 # a snapshot older than this is stale; use the receipt price instead
PAST_TARGET_DAYS = 14          # price_14d_ago_cents looks for a price this many days back ...
PAST_WINDOW = (12, 16)         # ... found between 12 and 16 days ago


@dataclass(frozen=True)
class CurrentPrice:
    product_id: int
    price_cents: int | None          # per piece, or per kg for weighed products
    unit_price_cents: int | None     # per measurement unit (€/kg, €/L), as Colruyt shows it
    unit: str | None
    promo_active: bool
    promo_text: str | None
    promo_end: date | None
    source: Literal["crawl", "receipt"]
    as_of: date
    price_14d_ago_cents: int | None


@dataclass(frozen=True)
class VariantPrice:
    technical_article_no: str
    name: str
    content: str | None
    unit_size: float | None          # size in `unit` (e.g. 2.0 for "2L"), None if unknown
    unit: str | None
    price_cents: int
    unit_price_cents: int | None


def current_prices(conn: sqlite3.Connection, *, today: date) -> dict[int, CurrentPrice]:
    """One CurrentPrice per product that has a fresh snapshot or a receipt line, keyed by product id.

    For weighed products price_cents is the price per kg (the snapshot's unit price).
    """
    weighed = _weighed_articles(conn)
    fresh_from = (today - timedelta(days=FRESH_DAYS)).isoformat()
    prices: dict[int, CurrentPrice] = {}
    # Only trusted mappings feed crawl prices; a low-confidence guess falls back to the receipt price.
    products = conn.execute(
        """select id, article_no,
                  case when mapping_status = 'confirmed' or coalesce(mapping_confidence, 1.0) >= 0.8
                       then technical_article_no end as technical_article_no
           from products order by id""").fetchall()
    for product_id, article_no, tech in products:
        is_weighed = article_no in weighed
        past = _price_14d_ago(conn, tech, today, is_weighed) if tech else None
        snap = _latest_snapshot(conn, tech) if tech else None
        if snap is not None and snap["crawl_day"] >= fresh_from and snap["price_cents"] is not None:
            per_kg = snap["unit_price_cents"] if is_weighed and snap["unit_price_cents"] is not None else None
            prices[product_id] = CurrentPrice(
                product_id=product_id,
                price_cents=per_kg if per_kg is not None else snap["price_cents"],
                unit_price_cents=snap["unit_price_cents"],
                unit=snap["unit"],
                promo_active=bool(snap["promo_active"]),
                promo_text=snap["promo_text"],
                promo_end=date.fromisoformat(snap["promo_end"]) if snap["promo_end"] else None,
                source="crawl",
                as_of=date.fromisoformat(snap["crawl_day"]),
                price_14d_ago_cents=past,
            )
            continue
        line = conn.execute(
            """select r.purchased_at, l.list_unit_price_milli from receipt_lines l
               join receipts r on r.id = l.receipt_id where l.article_no = ?
               order by r.purchased_at desc, l.id desc limit 1""",
            (article_no,),
        ).fetchone()
        if line is None:
            continue
        cents = _milli_to_cents(line[1])
        prices[product_id] = CurrentPrice(
            product_id=product_id,
            price_cents=cents,
            unit_price_cents=cents if is_weighed else None,
            unit="KG" if is_weighed else None,
            promo_active=False,
            promo_text=None,
            promo_end=None,
            source="receipt",
            as_of=date.fromisoformat(line[0][:10]),
            price_14d_ago_cents=past,
        )
    return prices


def variant_prices(conn: sqlite3.Connection) -> dict[int, list[VariantPrice]]:
    """Known pack-size variants per product, priced from their latest snapshot; unpriced ones are left out."""
    rows = conn.execute(
        """select v.product_id, v.technical_article_no, v.name, v.content, v.unit_size, v.unit,
                  s.price_cents, s.unit_price_cents
           from product_variants v
           join price_snapshots s on s.id = (
               select id from price_snapshots where technical_article_no = v.technical_article_no
               and price_cents is not null order by crawl_day desc, crawled_at desc limit 1)
           order by v.product_id, v.id"""
    )
    variants: dict[int, list[VariantPrice]] = {}
    for r in rows:
        variants.setdefault(r[0], []).append(
            VariantPrice(technical_article_no=r[1], name=r[2] or "", content=r[3], unit_size=r[4], unit=r[5],
                         price_cents=r[6], unit_price_cents=r[7])
        )
    return variants


def _weighed_articles(conn: sqlite3.Connection) -> set[int]:
    return {r[0] for r in conn.execute("select distinct article_no from receipt_lines where is_weighed")}


def _latest_snapshot(conn: sqlite3.Connection, tech: str) -> sqlite3.Row | None:
    cur = conn.execute(
        """select crawl_day, price_cents, unit_price_cents, unit, promo_active, promo_text, promo_end
           from price_snapshots where technical_article_no = ? and crawl_day is not null
           order by crawl_day desc, crawled_at desc limit 1""",
        (tech,),
    )
    cur.row_factory = sqlite3.Row
    return cur.fetchone()


def _price_14d_ago(conn: sqlite3.Connection, tech: str, today: date, is_weighed: bool) -> int | None:
    """The price in effect about 14 days ago: a snapshot 12-16 days old, else a price change in that window."""
    target = today - timedelta(days=PAST_TARGET_DAYS)
    lo = (today - timedelta(days=PAST_WINDOW[1])).isoformat()
    hi = (today - timedelta(days=PAST_WINDOW[0])).isoformat()
    snaps = conn.execute(
        """select crawl_day, price_cents, unit_price_cents from price_snapshots
           where technical_article_no = ? and crawl_day between ? and ? and price_cents is not null""",
        (tech, lo, hi),
    ).fetchall()
    if snaps:
        day, price, unit_price = min(snaps, key=lambda s: (_distance(s[0], target), s[0]))
        return unit_price if is_weighed and unit_price is not None else price
    changes = conn.execute(
        """select substr(changed_at, 1, 10), old_value, new_value from price_changes
           where technical_article_no = ? and field = 'price' and substr(changed_at, 1, 10) between ? and ?""",
        (tech, lo, hi),
    ).fetchall()
    if not changes:
        return None
    day, old, new = min(changes, key=lambda c: (_distance(c[0], target), c[0]))
    value = new if date.fromisoformat(day) <= target else old
    return int(value) if value is not None else None


def _distance(day: str, target: date) -> int:
    return abs((date.fromisoformat(day) - target).days)


def _milli_to_cents(milli: int) -> int:
    return (milli + 5) // 10
