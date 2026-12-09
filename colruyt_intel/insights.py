"""Load the prediction engine's inputs from SQLite and compute dashboard data.

The engine itself (colruyt_intel.predict) is pure; this module is the only bridge to the DB.
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from colruyt_intel.predict.types import ProductState, Trip


def _d(value: str | None) -> date | None:
    return date.fromisoformat(value[:10]) if value else None


def _flag(value: int | None) -> bool | None:
    return None if value is None else bool(value)


def load_states(conn: sqlite3.Connection) -> list[ProductState]:
    rows = conn.execute(
        """select p.id, p.article_no, p.name, p.is_perishable, p.is_frozen, p.content,
                  pp.cadence, pp.trips, pp.median_interval_days, pp.iqr_days, pp.typical_qty,
                  pp.units_per_day, pp.last_bought, pp.runs_out_on,
                  exists(select 1 from receipt_lines l where l.article_no = p.article_no and l.is_weighed) as weighed
           from products p join product_patterns pp on pp.product_id = p.id
           where p.mapping_status != 'ignored' and pp.last_bought is not null""").fetchall()
    return [ProductState(
        product_id=r["id"], article_no=r["article_no"], name=r["name"], is_weighed=bool(r["weighed"]),
        is_perishable=_flag(r["is_perishable"]), is_frozen=_flag(r["is_frozen"]), cadence=r["cadence"],
        trips=r["trips"], median_interval_days=r["median_interval_days"], iqr_days=r["iqr_days"],
        typical_qty=r["typical_qty"], units_per_day=r["units_per_day"], last_bought=_d(r["last_bought"]),
        runs_out_on=_d(r["runs_out_on"]), content=r["content"],
    ) for r in rows]


def load_trips(conn: sqlite3.Connection) -> list[Trip]:
    rows = conn.execute(
        """select r.purchased_at, r.paid_cents, coalesce(t.trip_type, 'big_weekly') as trip_type
           from receipts r left join trips t on t.receipt_id = r.id order by r.purchased_at""").fetchall()
    out = []
    for r in rows:
        day = _d(r["purchased_at"])
        out.append(Trip(day=day, weekday=day.weekday(), trip_type=r["trip_type"], paid_cents=r["paid_cents"]))
    return out


def receipt_totals(conn: sqlite3.Connection) -> list[tuple[date, int]]:
    return [(_d(r[0]), r[1]) for r in conn.execute("select purchased_at, paid_cents from receipts order by purchased_at")]


def last_week_lines(conn: sqlite3.Connection, *, today: date) -> list[tuple[int, float, int]]:
    """(product_id, qty, list unit price in cents) for every line bought in the previous ISO week."""
    monday = today - timedelta(days=today.weekday())
    start, end = monday - timedelta(days=7), monday
    rows = conn.execute(
        """select p.id, l.qty, l.list_unit_price_milli
           from receipt_lines l join receipts r on r.id = l.receipt_id
           join products p on p.article_no = l.article_no
           where substr(r.purchased_at, 1, 10) >= ? and substr(r.purchased_at, 1, 10) < ?""",
        (start.isoformat(), end.isoformat())).fetchall()
    return [(r[0], r[1], round(r[2] / 10)) for r in rows]


# -- dashboard ---------------------------------------------------------------------------------

from dataclasses import dataclass  # noqa: E402

from colruyt_intel.predict.advice import advise  # noqa: E402
from colruyt_intel.predict.basket import predict_basket  # noqa: E402
from colruyt_intel.predict.totals import price_effect, week_totals  # noqa: E402
from colruyt_intel.predict.trip import next_trip  # noqa: E402
from colruyt_intel.predict.types import Advice, Basket, NextTrip, WeekTotals  # noqa: E402
from colruyt_intel.pricing.prices import CurrentPrice, current_prices, variant_prices  # noqa: E402


@dataclass(frozen=True)
class Insights:
    next_trip: NextTrip
    basket: Basket
    advice: list[Advice]
    totals: WeekTotals
    price_effect_cents: int
    prices: dict[int, CurrentPrice]

    @property
    def prices_from(self) -> str:
        sources = {p.source for p in self.prices.values()}
        if sources == {"crawl"}:
            return "crawl"
        return "mixed" if "crawl" in sources else "receipt"


def compute_insights(conn: sqlite3.Connection, today: date) -> Insights:
    states = load_states(conn)
    prices = current_prices(conn, today=today)
    nxt = next_trip(load_trips(conn), today)
    return Insights(
        next_trip=nxt,
        basket=predict_basket(states, prices, nxt, today),
        advice=advise(states, prices, variant_prices(conn), nxt, today),
        totals=week_totals(receipt_totals(conn), today),
        price_effect_cents=price_effect(last_week_lines(conn, today=today), prices),
        prices=prices,
    )
