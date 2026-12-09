"""Dashboard data: summary, predicted basket, advice."""
from __future__ import annotations

import sqlite3
from dataclasses import asdict

from fastapi import APIRouter, Depends, Request

from colruyt_intel.api.deps import get_conn
from colruyt_intel.insights import Insights, compute_insights
from colruyt_intel.predict.types import NextTrip

router = APIRouter(prefix="/api")


def _insights(request: Request, conn: sqlite3.Connection) -> Insights:
    return compute_insights(conn, request.app.state.today())


def _trip(nxt: NextTrip, ins: Insights) -> dict:
    return {"date": nxt.day.isoformat(), "trip_type": nxt.trip_type, "reason": nxt.reason,
            "item_count": len(ins.basket.items), "total_cents": ins.basket.total_cents}


@router.get("/summary")
def summary(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    ins = _insights(request, conn)
    last_week = ins.totals.last_week_cents
    diff = ins.basket.total_cents - last_week
    counts = {"buy_now": 0, "delay": 0, "bulk": 0}
    for a in ins.advice:
        counts[a.kind] += 1
    run = conn.execute("select started_at, finished_at, status from crawl_runs order by id desc limit 1").fetchone()
    return {
        "next_trip": _trip(ins.next_trip, ins),
        "this_week_cents": ins.totals.this_week_cents,
        "last_week_cents": last_week,
        "diff_cents": diff,
        "diff_pct": round(diff * 100 / last_week, 1) if last_week else None,
        "price_effect_cents": ins.price_effect_cents,
        "advice_counts": counts,
        "last_crawl": dict(run) if run else None,
        "prices_from": ins.prices_from,
    }


@router.get("/basket")
def basket(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    ins = _insights(request, conn)
    return {"next_trip": _trip(ins.next_trip, ins), "items": [asdict(i) for i in ins.basket.items],
            "total_cents": ins.basket.total_cents}


@router.get("/advice")
def advice(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    return [asdict(a) for a in _insights(request, conn).advice]
