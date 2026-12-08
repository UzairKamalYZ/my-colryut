"""Command line: python -m colruyt_intel.cli import DIR [--db PATH]"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from colruyt_intel.db.schema import connect, init_db
from colruyt_intel.ingest.importer import ImportResult, import_file
from colruyt_intel.ingest.pdf_text import NoTextLayer, extract_pages  # noqa: F401  (NoTextLayer re-exported)
from colruyt_intel.ingest.summary import eur, format_summary  # noqa: F401  (eur re-exported)
from colruyt_intel.logging_setup import setup_logging
from colruyt_intel.settings import Settings

log = logging.getLogger("colruyt_intel.cli")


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
        print(format_summary(conn, results))
    finally:
        conn.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="colruyt_intel.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p_import = sub.add_parser("import", help="import every receipt PDF in a folder")
    p_import.add_argument("dir")
    p_import.add_argument("--db", help="SQLite file (default: COLRUYT_DB_FILE)")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    setup_logging(settings.log_dir)
    if args.command == "import":
        return _cmd_import(args, settings)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
