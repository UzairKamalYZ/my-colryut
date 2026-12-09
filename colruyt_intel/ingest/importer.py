"""Import one receipt (PDF, or a photo of a paper receipt): hash → dedupe → parse → store file + rows
in one transaction.

A PDF with a text layer is read by the text parser. A PDF without one (a phone scan) and a
JPG/PNG/WebP photo are read with OCR (ocr.py + ocr_parser.py)."""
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

from colruyt_intel.ingest.ocr import OcrUnavailable, UnreadableImage, is_image_file, ocr_passes
from colruyt_intel.ingest.ocr_parser import OCR_PARSER_VERSION, OcrContext, parse_ocr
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


def ocr_context(conn: sqlite3.Connection) -> OcrContext:
    """Article numbers and store codes from earlier receipts: OCR readings are checked against them.
    Labels from text PDFs win over labels that were themselves read with OCR."""
    known: dict[int, str] = {}
    for article_no, label, from_ocr in conn.execute(
            """select l.article_no, l.raw_label, r.parser_version like 'ocr%'
               from receipt_lines l join receipts r on r.id = l.receipt_id order by r.purchased_at"""):
        if not from_ocr or article_no not in known:
            known[article_no] = label
    for article_no, name in conn.execute("select article_no, name from products"):
        known.setdefault(article_no, name)
    codes = {code: name for code, name in conn.execute(
        "select store_code, store_name from receipts where store_code is not null order by parser_version like 'ocr%' desc, purchased_at")}
    return OcrContext(known_articles=known, known_store_codes=codes)


def read_with_ocr(path: Path, ctx: OcrContext) -> ParsedReceipt:
    return parse_ocr(ocr_passes(path), ctx)


def import_file(
    conn: sqlite3.Connection,
    path: Path,
    receipts_dir: Path,
    *,
    extractor: Callable[[Path], list[str]] = extract_pages,
    ocr_reader: Callable[[Path, OcrContext], ParsedReceipt] = read_with_ocr,
) -> ImportResult:
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    found = conn.execute("select id from receipts where file_sha256 = ?", (sha,)).fetchone()
    if found:
        return ImportResult(path, "duplicate", found[0], "same file already imported")

    version = PARSER_VERSION
    try:
        if is_image_file(path):
            receipt, version = ocr_reader(path, ocr_context(conn)), OCR_PARSER_VERSION
        else:
            try:
                receipt = parse_receipt(extractor(path))
            except NoTextLayer:
                log.info("%s has no text layer (photo/scan) — reading it with OCR", path.name)
                receipt, version = ocr_reader(path, ocr_context(conn)), OCR_PARSER_VERSION
    except (NoTextLayer, NotAReceipt, OcrUnavailable, UnreadableImage) as exc:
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
    stored = receipts_dir / f"{sha}{path.suffix.lower() if is_image_file(path) else '.pdf'}"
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
                    json.dumps(receipt.unparsed, ensure_ascii=False), version, stored.name,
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
