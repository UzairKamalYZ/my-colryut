"""Import one receipt PDF: hash → dedupe → parse → store PDF + rows in one transaction."""
from __future__ import annotations

import hashlib
import json
import logging
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal

from colruyt_intel.ingest.pdf_text import NoTextLayer, extract_pages
from colruyt_intel.ingest.receipt_parser import PARSER_VERSION, NotAReceipt, parse_receipt
from colruyt_intel.models import ParsedReceipt

log = logging.getLogger(__name__)

Status = Literal["imported", "duplicate", "mismatch", "failed"]


@dataclass
class ImportResult:
    path: Path
    status: Status
    receipt_id: int | None = None
    reason: str | None = None


def natural_key(receipt: ParsedReceipt) -> str:
    return f"{receipt.store_code or receipt.store_name}|{receipt.purchased_at:%Y-%m-%dT%H:%M}|{receipt.paid_cents}"


def import_file(
    conn: sqlite3.Connection,
    path: Path,
    receipts_dir: Path,
    *,
    extractor: Callable[[Path], list[str]] = extract_pages,
) -> ImportResult:
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    found = conn.execute("select id from receipts where file_sha256 = ?", (sha,)).fetchone()
    if found:
        return ImportResult(path, "duplicate", found[0], "same file already imported")

    try:
        receipt = parse_receipt(extractor(path))
    except (NoTextLayer, NotAReceipt) as exc:
        log.warning("Import failed for %s: %s", path.name, exc)
        return ImportResult(path, "failed", None, str(exc))
    except Exception as exc:  # unexpected parser bug: keep going with the batch
        log.exception("Unexpected error parsing %s", path.name)
        return ImportResult(path, "failed", None, f"parser error: {exc}")

    key = natural_key(receipt)
    found = conn.execute("select id from receipts where natural_key = ?", (key,)).fetchone()
    if found:
        return ImportResult(path, "duplicate", found[0], "same receipt already imported (other file)")

    status: Status = "mismatch" if receipt.mismatch_cents or receipt.unparsed else "imported"
    receipts_dir.mkdir(parents=True, exist_ok=True)
    stored = receipts_dir / f"{sha}.pdf"
    try:
        with conn:
            cur = conn.execute(
                """insert into receipts (file_sha256, natural_key, purchased_at, store_code, store_name,
                   store_address, cashier, total_merchandise_cents, food_inc_cents, deposits_cents,
                   bulk_discount_cents, xtra_discount_cents, paid_cents, payments, pages, status,
                   mismatch_cents, unparsed, parser_version, pdf_path, imported_at)
                   values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    sha, key, receipt.purchased_at.strftime("%Y-%m-%dT%H:%M"), receipt.store_code,
                    receipt.store_name, receipt.store_address, receipt.cashier,
                    receipt.total_merchandise_cents, receipt.food_inc_cents, receipt.deposits_cents,
                    receipt.bulk_discount_total_cents, receipt.xtra_discount_total_cents, receipt.paid_cents,
                    json.dumps(receipt.payments), receipt.pages,
                    "ok" if status == "imported" else "mismatch", receipt.mismatch_cents,
                    json.dumps(receipt.unparsed, ensure_ascii=False), PARSER_VERSION, stored.name,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
            receipt_id = cur.lastrowid
            conn.executemany(
                """insert into receipt_lines (receipt_id, line_no, page, tva, article_no, raw_label, qty,
                   is_weighed, unit_price_net_milli, list_unit_price_milli, amount_cents,
                   bulk_discount_cents, xtra_discount_cents, xtra_code)
                   values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [
                    (receipt_id, l.line_no, l.page, l.tva, l.article_no, l.raw_label, l.qty, int(l.is_weighed),
                     l.unit_price_net_milli, l.list_unit_price_milli, l.amount_cents, l.bulk_discount_cents,
                     l.xtra_discount_cents, l.xtra_code)
                    for l in receipt.lines
                ],
            )
            shutil.copyfile(path, stored)
    except Exception:
        stored.unlink(missing_ok=True)
        raise

    if status == "mismatch":
        log.warning("Imported %s with mismatch %s cents, unparsed=%s", path.name, receipt.mismatch_cents,
                    receipt.unparsed)
    reason = None if status == "imported" else f"difference {receipt.mismatch_cents} cents, {len(receipt.unparsed)} unknown line(s)"
    return ImportResult(path, status, receipt_id, reason)
