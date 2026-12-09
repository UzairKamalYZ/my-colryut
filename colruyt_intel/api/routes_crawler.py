"""Crawler status and run-now."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request

from colruyt_intel.api.deps import get_conn

router = APIRouter(prefix="/api/crawler")


@router.get("")
def crawler_status(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    runs = conn.execute(
        """select id, started_at, finished_at, status, trigger, products_ok, products_failed, blocked, error
           from crawl_runs order by id desc limit 30""").fetchall()
    backoff = conn.execute("select blocked_until, level from source_backoff where blocked_until is not null"
                           " order by blocked_until desc limit 1").fetchone()
    service = request.app.state.crawler
    status = service.status() if service is not None else {}
    return {
        "runs": [{**dict(r), "blocked": bool(r["blocked"])} for r in runs],
        "backoff": dict(backoff) if backoff else None,
        "next_run_at": status.get("next_run_at"),
        "run_now_pending": bool(status.get("run_now_pending")),
        "running": bool(status.get("running")),
    }


@router.post("/run")
def run_now(request: Request) -> dict:
    service = request.app.state.crawler
    if service is None:
        raise HTTPException(503, "the crawler is not running in this process")
    if not service.request_run_now():
        raise HTTPException(429, "a crawl ran or is running less than 15 minutes ago; try again later")
    return {"ok": True}
