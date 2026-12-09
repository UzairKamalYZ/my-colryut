"""Nightly price crawl (plan Track 4): snapshots, change detection, variant discovery, retention.

Politeness is the client's job (ColruytApiSource pacing); this module only backs off: a block stops
the run and stores the backoff, and every run is skipped while that backoff is active.
Run rows follow the uk-agents crawl_runs / crawl_run_sites contract that my-stats reads.
"""
from __future__ import annotations

from typing import Callable

import logging
import math
import sqlite3
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from typing import Any, Protocol, Sequence
from zoneinfo import ZoneInfo

from colruyt_intel.pricing.backoff import blocked_until, clear, record_block
from colruyt_intel.pricing.changes import last_snapshot, record_changes
from colruyt_intel.pricing.colruyt_api import BATCH_SIZE, quote_from_product
from colruyt_intel.pricing.retention import purge
from colruyt_intel.pricing.source import SourceBlocked
from colruyt_intel.pricing.variants import discover_variants

log = logging.getLogger(__name__)

LOCAL_TZ = "Europe/Brussels"
DEFAULT_SNAPSHOT_DAYS = 21
_END_KEYS = ("publicationEndDate", "activeEndDate", "endDate")
_TEXT_KEYS = ("description", "longDescription", "name")


class CrawlSource(Protocol):
    name: str

    def fetch_products(self, technical_article_nos: Sequence[str]) -> list[dict[str, Any]]: ...

    def search_products(self, term: str) -> list[dict[str, Any]]: ...


@dataclass(frozen=True)
class CrawlReport:
    run_id: int
    status: str            # ok | stopped | failed
    products_ok: int
    products_failed: int
    changes: int
    blocked: bool


class _CountingSource:
    """Counts API calls (pages) for crawl_run_sites; the model.json key read is not counted."""

    def __init__(self, source: CrawlSource) -> None:
        self._source = source
        self.name = source.name
        self.pages = 0

    def fetch_products(self, technical_article_nos: Sequence[str]) -> list[dict[str, Any]]:
        self.pages += math.ceil(len(technical_article_nos) / BATCH_SIZE)
        return self._source.fetch_products(technical_article_nos)

    def search_products(self, term: str) -> list[dict[str, Any]]:
        self.pages += 1
        return self._source.search_products(term)


def run_crawl(conn: sqlite3.Connection, source: CrawlSource, *, place_id: int, now: datetime,
              trigger: str = "schedule", variant_searches: int = 5,
              snapshot_days: int = DEFAULT_SNAPSHOT_DAYS, tz: str = LOCAL_TZ,
              clock: Callable[[], datetime] | None = None) -> CrawlReport:
    """`clock` gives the time of a block (default: `now`), so a long run's backoff starts at the block."""
    now = now.astimezone(timezone.utc)
    started = now.isoformat(timespec="seconds")
    site = f"colruyt-{place_id}"

    until = blocked_until(conn, source.name)
    if until is not None and until > now:
        error = f"backing off until {until.isoformat(timespec='seconds')}"
        with conn:
            run_id = conn.execute(
                """insert into crawl_runs (started_at, finished_at, status, error, trigger)
                   values (?, ?, 'stopped', ?, ?)""",
                (started, started, error, trigger),
            ).lastrowid
            conn.execute("insert into crawl_run_sites (run_id, site, status, detail) values (?, ?, 'skipped', ?)",
                         (run_id, site, error))
        log.warning("Crawl skipped: %s is %s", source.name, error)
        return CrawlReport(run_id, "stopped", 0, 0, 0, False)

    with conn:
        run_id = conn.execute("insert into crawl_runs (started_at, status, trigger) values (?, 'running', ?)",
                              (started, trigger)).lastrowid
    counting = _CountingSource(source)
    crawl_day = now.astimezone(ZoneInfo(tz)).date().isoformat()
    ok = failed = found = indexed = changes = 0
    status, site_status, blocked, error = "ok", "ok", False, None
    detail: str | None = None   # note on the site row only (my-stats shows crawl_runs.error as a failure)
    try:
        owners = _owners(conn)
        nos = list(owners) + [n for n in _variant_nos(conn) if n not in owners]
        products = counting.fetch_products(nos) if nos else []
        found = len(products)
        wanted = set(nos)
        crawled = {str(p["technicalArticleNumber"]): p for p in products
                   if p.get("technicalArticleNumber") is not None and str(p["technicalArticleNumber"]) in wanted}
        with conn:
            for tech, product in crawled.items():
                quote = quote_from_product(product)
                if quote.promo_active:
                    text, end = promo_from_product(product)
                    quote = replace(quote, promo_text=text, promo_end=end)
                changes += record_changes(conn, owners.get(tech), last_snapshot(conn, tech, place_id), quote, now=now)
                conn.execute(
                    """insert into price_snapshots (product_id, technical_article_no, place_id, price_cents,
                       unit_price_cents, unit, promo_active, promo_text, promo_end, available, crawled_at, crawl_day)
                       values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       on conflict(technical_article_no, place_id, crawl_day) do update set
                       product_id = excluded.product_id, price_cents = excluded.price_cents,
                       unit_price_cents = excluded.unit_price_cents, unit = excluded.unit,
                       promo_active = excluded.promo_active, promo_text = excluded.promo_text,
                       promo_end = excluded.promo_end, available = excluded.available,
                       crawled_at = excluded.crawled_at""",
                    (owners.get(tech), tech, place_id, quote.price_cents, quote.unit_price_cents, quote.unit,
                     int(quote.promo_active), quote.promo_text,
                     quote.promo_end.isoformat() if quote.promo_end else None, int(quote.available), started,
                     crawl_day),
                )
                indexed += 1
        ok, failed = len(crawled), len(nos) - len(crawled)
        if failed:
            missing = [n for n in nos if n not in crawled]
            detail = (f"{failed} of {len(nos)} products not returned by Colruyt: "
                      + ", ".join(missing[:MISSING_LISTED]) + (" …" if failed > MISSING_LISTED else ""))
            log.warning(detail)
        discover_variants(conn, counting, crawled, now=now, limit=variant_searches)
        purge(conn, now=now, snapshot_days=snapshot_days)
        clear(conn, source.name)
    except SourceBlocked as exc:
        record_block(conn, source.name, exc.status, exc.retry_after, clock() if clock else now)
        status, site_status, blocked, error = "stopped", "blocked", True, str(exc)
    except Exception as exc:  # recorded on the run; the scheduler keeps going
        log.exception("Crawl failed")
        status, site_status, error = "failed", "error", f"{type(exc).__name__}: {exc}"

    finished = max(now, datetime.now(timezone.utc)).isoformat(timespec="seconds")
    with conn:
        conn.execute(
            """update crawl_runs set finished_at = ?, status = ?, error = ?, products_ok = ?, products_failed = ?,
               blocked = ? where id = ?""",
            (finished, status, error, ok, failed, int(blocked), run_id),
        )
        conn.execute(
            """insert into crawl_run_sites (run_id, site, status, pages, found, new, indexed, detail)
               values (?, ?, ?, ?, ?, ?, ?, ?)""",
            (run_id, site, site_status, counting.pages, found, changes, indexed, error or detail),
        )
    report = CrawlReport(run_id, status, ok, failed, changes, blocked)
    log.info("Crawl %s: %s", trigger, report)
    return report


def promo_from_product(product: dict[str, Any]) -> tuple[str | None, date | None]:
    """(text, end date) of the product's promotion, read defensively (the real fields are not documented).

    Takes `promotion` or `promotions` (a list of dicts). The promotion ending first wins; the text comes
    from description / longDescription / name, else the first benefit percentage ("-30%").
    """
    promos = product.get("promotion") or product.get("promotions")
    if not isinstance(promos, list):
        return None, None
    parsed = [(_promo_end(p), _promo_text(p)) for p in promos if isinstance(p, dict)]
    if not parsed:
        return None, None
    parsed.sort(key=lambda e: (e[0] is None, e[0] or date.min))
    text = next((t for _, t in parsed if t), None)
    return text, parsed[0][0]


def _promo_end(promo: dict[str, Any]) -> date | None:
    for key in _END_KEYS:
        value = promo.get(key)
        if isinstance(value, str):
            try:
                return date.fromisoformat(value[:10])
            except ValueError:
                continue
    return None


def _promo_text(promo: dict[str, Any]) -> str | None:
    for key in _TEXT_KEYS:
        value = promo.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    benefits = promo.get("benefit")
    if isinstance(benefits, list) and benefits and isinstance(benefits[0], dict):
        try:
            pct = float(benefits[0].get("benefitPercentage"))
        except (TypeError, ValueError):
            return None
        return f"-{pct:g}%"
    return None


# Mappings we trust for prices: confirmed by you, or automatic with confidence >= the review threshold.
TRUSTED_MAPPING = ("technical_article_no is not null and mapping_status != 'ignored'"
                   " and (mapping_status = 'confirmed' or coalesce(mapping_confidence, 1.0) >= 0.8)")
MISSING_LISTED = 20


def _owners(conn: sqlite3.Connection) -> dict[str, int]:
    """Technical number -> product id (the lowest id when two products share a number), in id order."""
    owners: dict[str, int] = {}
    for pid, tech in conn.execute(
        f"""select id, technical_article_no from products
           where {TRUSTED_MAPPING} order by id"""
    ):
        owners.setdefault(str(tech), pid)
    return owners


def _variant_nos(conn: sqlite3.Connection) -> list[str]:
    return list(dict.fromkeys(str(r[0]) for r in conn.execute(
        "select technical_article_no from product_variants order by id")))
