"""The nightly job: crawl prices, then finish a few pending mappings and fill missing product info, back up the DB.

All Colruyt calls share one backoff: once anything is blocked, the rest of the night makes no calls
(the crawl then records a 'stopped' run, which my-stats shows).
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from colruyt_intel.catalog.mapping import is_perishable, map_products, refresh_perishable
from colruyt_intel.pricing.backoff import blocked_until, record_block
from colruyt_intel.pricing.crawler import CrawlReport, run_crawl
from colruyt_intel.pricing.source import SourceBlocked

log = logging.getLogger(__name__)

MAP_PER_NIGHT = 20
BACKFILL_PER_NIGHT = 100
BACKUPS_KEPT = 14


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _blocked(conn: sqlite3.Connection, source, now: datetime) -> bool:
    until = blocked_until(conn, source.name)
    return until is not None and until > now


def backfill_product_info(conn: sqlite3.Connection, source, *, limit: int = BACKFILL_PER_NIGHT) -> int:
    """Fill is_frozen / image / category / content for mapped products that lack them (one batch call)."""
    rows = conn.execute(
        """select id, technical_article_no from products
           where technical_article_no is not null and is_frozen is null and mapping_status != 'ignored'
           limit ?""", (limit,)).fetchall()
    if not rows:
        return 0
    by_tech = {r["technical_article_no"]: r["id"] for r in rows}
    found = {str(p["technicalArticleNumber"]): p for p in source.fetch_products(list(by_tech))}
    n = 0
    with conn:
        for tech, product_id in by_tech.items():
            p = found.get(tech)
            if p is None:
                continue
            conn.execute(
                """update products set is_frozen = ?, image_url = coalesce(image_url, ?),
                   category = coalesce(category, ?), content = coalesce(content, ?),
                   is_perishable = coalesce(is_perishable, ?) where id = ?""",
                (int(bool(p.get("IsFrozenArticle") or p.get("isFrozenArticle"))),
                 p.get("thumbNail") or p.get("fullImage"), p.get("topCategoryName"), p.get("content"),
                 int(is_perishable(p)), product_id))
            n += 1
    return n


def backup_db(conn: sqlite3.Connection, backup_dir: Path, *, today: str, keep: int = BACKUPS_KEPT) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"colruyt-{today}.db"
    dest = sqlite3.connect(target)
    try:
        conn.backup(dest)
    finally:
        dest.close()
    backups = sorted(backup_dir.glob("colruyt-*.db"))
    for old in backups[:-keep]:
        old.unlink()
    return target


def nightly_job(conn: sqlite3.Connection, source, *, place_id: int, now: datetime, trigger: str,
                backup_dir: Path, map_limit: int = MAP_PER_NIGHT,
                snapshot_days: int = 21, tz: str = "Europe/Brussels") -> CrawlReport:
    # Prices first: Colruyt blocks after roughly 50 calls an hour, and tonight's prices matter most.
    report = run_crawl(conn, source, place_id=place_id, now=now, trigger=trigger,
                       snapshot_days=snapshot_days, tz=tz, clock=_utcnow)
    # Then use what is left of the budget: finish pending mappings (priced from tomorrow), fill product info.
    if not _blocked(conn, source, now):
        mapping = map_products(conn, source, now=now, clock=_utcnow, limit=map_limit)
        if mapping.mapped_exact or mapping.mapped_search or mapping.unmatched:
            log.info("Nightly mapping: %s", mapping)
    if not _blocked(conn, source, now):
        try:
            filled = backfill_product_info(conn, source)
            if filled:
                log.info("Filled product info for %d products", filled)
        except SourceBlocked as exc:
            record_block(conn, source.name, exc.status, exc.retry_after, _utcnow())
    refresh_perishable(conn)
    try:
        backup_db(conn, backup_dir, today=now.astimezone(ZoneInfo(tz)).date().isoformat())
    except Exception:
        log.exception("Nightly backup failed")
    return report
