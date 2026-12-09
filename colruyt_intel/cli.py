"""Command line.

  python -m colruyt_intel.cli import DIR [--db PATH]   import receipt PDFs, then relearn patterns
  python -m colruyt_intel.cli map                      map receipt articles to the Colruyt catalog
  python -m colruyt_intel.cli patterns [--all]         print the cadence table
  python -m colruyt_intel.cli recompute                recompute trips and every product pattern
  python -m colruyt_intel.cli crawl --once             one price crawl now (the nightly one runs in the app)
  python -m colruyt_intel.cli purge                    apply snapshot and crawl-run retention now
"""
from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from colruyt_intel.catalog.mapping import map_products, sync_products_from_receipts
from colruyt_intel.db.schema import connect, init_db
from colruyt_intel.ingest.importer import ImportResult, import_file
from colruyt_intel.ingest.pdf_text import NoTextLayer, extract_pages  # noqa: F401  (NoTextLayer re-exported)
from colruyt_intel.ingest.summary import eur, format_summary  # noqa: F401  (eur re-exported)
from colruyt_intel.logging_setup import setup_logging
from colruyt_intel.patterns.recompute import recompute_patterns, recompute_trips
from colruyt_intel.pricing.backoff import blocked_until
from colruyt_intel.pricing.colruyt_api import ColruytApiError, ColruytApiSource
from colruyt_intel.pricing.crawler import run_crawl
from colruyt_intel.pricing.retention import purge
from colruyt_intel.settings import Settings

log = logging.getLogger("colruyt_intel.cli")

CADENCES = ("weekly", "biweekly", "monthly", "irregular", "one-off")


def make_source(settings: Settings) -> ColruytApiSource:
    return ColruytApiSource(settings.place_id, lang=settings.lang)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def learn(conn, article_nos: set[int] | None) -> int:
    """Refresh the product master, trip types and the patterns of the given articles (None = all)."""
    sync_products_from_receipts(conn)
    recompute_trips(conn)
    return recompute_patterns(conn, article_nos, now=_now())


def _cmd_import(args: argparse.Namespace, settings: Settings) -> int:
    folder = Path(args.dir).expanduser()
    if not folder.is_dir():
        print(f"Not a folder: {folder}", file=sys.stderr)
        return 2
    pdfs = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")
    db_file = Path(args.db).expanduser() if args.db else settings.db_file
    # PDFs always live next to the DB they belong to, so a trial --db never touches the real data folder
    receipts_dir = db_file.parent / "receipts" if args.db else settings.receipts_dir
    conn = connect(db_file)
    try:
        init_db(conn)
        results: list[ImportResult] = []
        for pdf in pdfs:
            result = import_file(conn, pdf, receipts_dir, extractor=extract_pages)
            log.info("%s: %s%s", pdf.name, result.status, f" ({result.reason})" if result.reason else "")
            results.append(result)
        new_ids = [r.receipt_id for r in results if r.status in ("imported", "mismatch") and r.receipt_id]
        if new_ids:
            marks = ",".join("?" * len(new_ids))
            affected = {row[0] for row in conn.execute(
                f"select distinct article_no from receipt_lines where receipt_id in ({marks})", new_ids)}
            n = learn(conn, affected)
            log.info("Recomputed %d product patterns after import", n)
        print(format_summary(conn, results))
    finally:
        conn.close()
    return 0


def _cmd_map(settings: Settings) -> int:
    conn = connect(settings.db_file)
    try:
        init_db(conn)
        sync_products_from_receipts(conn)
        source = make_source(settings)
        try:
            report = map_products(conn, source, now=_now(), clock=_now)
        except ColruytApiError as exc:
            log.error("Mapping stopped: %s", exc)
            print(f"Mapping stopped by an API error: {exc}. Progress so far is kept; run `map` again later.")
            return 1
        finally:
            source.close()
        print("Mapping")
        print(f"  mapped_exact: {report.mapped_exact}  mapped_search: {report.mapped_search}  "
              f"needs_review: {report.needs_review}  unmatched: {report.unmatched}  remaining: {report.remaining}")
        if report.blocked:
            until = conn.execute("select blocked_until from source_backoff order by blocked_until desc limit 1").fetchone()
            print(f"  Colruyt blocked us; stopped and backing off until {until[0] if until else '?'} (UTC).")
        status = Counter(r[0] for r in conn.execute(
            "select case when mapping_status = 'auto' and technical_article_no is not null and mapping_confidence < 0.8"
            " then 'needs review' when mapping_status = 'auto' and technical_article_no is null then 'not mapped yet'"
            " else mapping_status end from products"))
        print("  products: " + ", ".join(f"{k}: {v}" for k, v in sorted(status.items())))
    finally:
        conn.close()
    return 0


def _cmd_patterns(args: argparse.Namespace, settings: Settings) -> int:
    conn = connect(settings.db_file)
    try:
        init_db(conn)
        rows = conn.execute(
            """select p.article_no, p.name, p.mapping_status, p.technical_article_no, p.mapping_confidence,
                      pp.trips, pp.cadence, pp.median_interval_days, pp.typical_qty, pp.units_per_day,
                      pp.runs_out_on, pp.typical_weekday, pp.explanation,
                      exists(select 1 from receipt_lines l where l.article_no = p.article_no and l.is_weighed) as weighed
               from products p join product_patterns pp on pp.product_id = p.id
               order by pp.trips desc, p.name""").fetchall()
        counts = Counter(r["cadence"] for r in rows)
        print("Cadence classes: " + "  ".join(f"{c}: {counts.get(c, 0)}" for c in CADENCES))
        trip_types = Counter(r[0] for r in conn.execute("select trip_type from trips"))
        print("Trip types:      " + "  ".join(f"{k}: {v}" for k, v in sorted(trip_types.items())))
        shown = rows if args.all else [r for r in rows if r["trips"] >= 3]
        print()
        print(f"{'art':>6}  {'product':40} {'trips':>5} {'cadence':9} {'gap':>5} {'qty/trip':>9} "
              f"{'per day':>8} {'runs out':>10}  mapping")
        days = "Mon Tue Wed Thu Fri Sat Sun".split()
        for r in shown:
            unit = "kg" if r["weighed"] else ""
            gap = f"{r['median_interval_days']:.0f} d" if r["median_interval_days"] is not None else "-"
            qty = f"{r['typical_qty']:.3g}{unit}" if r["typical_qty"] is not None else "-"
            rate = f"{r['units_per_day']:.2f}{unit}" if r["units_per_day"] is not None else "-"
            runs_out = r["runs_out_on"] or "-"
            if r["technical_article_no"] is None:
                mapping = r["mapping_status"] if r["mapping_status"] != "auto" else "not mapped yet"
            elif (r["mapping_confidence"] or 0) < 0.8 and r["mapping_status"] == "auto":
                mapping = f"review ({r['mapping_confidence']:.2f})"
            else:
                mapping = "ok" if r["mapping_status"] == "auto" else r["mapping_status"]
            print(f"{r['article_no']:>6}  {r['name'][:40]:40} {r['trips']:>5} {r['cadence']:9} {gap:>5} "
                  f"{qty:>9} {rate:>8} {runs_out:>10}  {mapping}")
        if not args.all:
            print(f"\n({len(rows) - len(shown)} products bought on fewer than 3 trips hidden; use --all)")
    finally:
        conn.close()
    return 0


def _cmd_recompute(settings: Settings) -> int:
    conn = connect(settings.db_file)
    try:
        init_db(conn)
        n = learn(conn, None)
        print(f"Recomputed trips and {n} product patterns.")
    finally:
        conn.close()
    return 0


def _cmd_crawl(args: argparse.Namespace, settings: Settings) -> int:
    if not args.once:
        print("Use `crawl --once` for a manual run; the nightly crawl runs inside the app "
              "(python -m colruyt_intel.main).", file=sys.stderr)
        return 2
    conn = connect(settings.db_file)
    try:
        init_db(conn)
        source = make_source(settings)
        try:
            report = run_crawl(conn, source, place_id=settings.place_id, now=_now(), trigger="once",
                               snapshot_days=settings.snapshot_retention_days, tz=settings.timezone)
        finally:
            source.close()
        print("Crawl")
        print(f"  status: {report.status}  products_ok: {report.products_ok}  "
              f"products_failed: {report.products_failed}  changes: {report.changes}")
        error = conn.execute("select error from crawl_runs where id = ?", (report.run_id,)).fetchone()[0]
        until = blocked_until(conn, source.name)
        if report.blocked or (until is not None and until > _now()):
            print(f"  Colruyt blocked us; backing off until {until.isoformat(timespec='seconds') if until else '?'} (UTC).")
        elif error:
            print(f"  error: {error}")
    finally:
        conn.close()
    return 0 if report.status == "ok" else 1


def _cmd_purge(settings: Settings) -> int:
    conn = connect(settings.db_file)
    try:
        init_db(conn)
        snapshots, runs = purge(conn, now=_now(), snapshot_days=settings.snapshot_retention_days)
        print(f"Retention: snapshots removed: {snapshots} (older than {settings.snapshot_retention_days} days), "
              f"runs removed: {runs} (older than 90 days)")
    finally:
        conn.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="colruyt_intel.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p_import = sub.add_parser("import", help="import every receipt PDF in a folder")
    p_import.add_argument("dir")
    p_import.add_argument("--db", help="SQLite file (default: COLRUYT_DB_FILE)")
    sub.add_parser("map", help="map receipt articles to the Colruyt catalog (calls colruyt.be)")
    p_patterns = sub.add_parser("patterns", help="print the cadence table")
    p_patterns.add_argument("--all", action="store_true", help="include products bought on fewer than 3 trips")
    sub.add_parser("recompute", help="recompute trip types and all product patterns")
    p_crawl = sub.add_parser("crawl", help="crawl current prices from colruyt.be")
    p_crawl.add_argument("--once", action="store_true", help="run one crawl now and exit")
    sub.add_parser("purge", help="delete old price snapshots and crawl runs")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    setup_logging(settings.log_dir)
    if args.command == "import":
        return _cmd_import(args, settings)
    if args.command == "map":
        return _cmd_map(settings)
    if args.command == "patterns":
        return _cmd_patterns(args, settings)
    if args.command == "recompute":
        return _cmd_recompute(settings)
    if args.command == "crawl":
        return _cmd_crawl(args, settings)
    if args.command == "purge":
        return _cmd_purge(settings)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
