"""Receipts: list, detail, multi-file upload."""
from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile

from colruyt_intel.api.deps import get_conn
from colruyt_intel.ingest.importer import import_file
from colruyt_intel.learning import articles_of_receipts, learn

router = APIRouter(prefix="/api/receipts")

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


def _file_kind(data: bytes) -> str | None:
    """File suffix from the first bytes: PDFs and photos of paper receipts are accepted."""
    if data.startswith(b"%PDF"):
        return ".pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


@router.get("")
def list_receipts(conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    rows = conn.execute(
        """select r.id, r.purchased_at, r.store_name, r.paid_cents, r.status, r.mismatch_cents,
                  r.bulk_discount_cents, r.xtra_discount_cents, t.trip_type,
                  (select count(*) from receipt_lines l where l.receipt_id = r.id) as lines
           from receipts r left join trips t on t.receipt_id = r.id
           order by r.purchased_at desc""").fetchall()
    return [dict(r) for r in rows]


@router.get("/{receipt_id}")
def receipt_detail(receipt_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    r = conn.execute("select * from receipts where id = ?", (receipt_id,)).fetchone()
    if r is None:
        raise HTTPException(404, "receipt not found")
    receipt = {k: r[k] for k in ("id", "purchased_at", "store_name", "store_address", "store_code", "paid_cents",
                                 "total_merchandise_cents", "bulk_discount_cents", "xtra_discount_cents",
                                 "status", "mismatch_cents", "pages")}
    receipt["payments"] = json.loads(r["payments"] or "[]")
    receipt["unparsed"] = json.loads(r["unparsed"] or "[]")
    lines = conn.execute(
        """select article_no, raw_label, qty, is_weighed, unit_price_net_milli, amount_cents,
                  bulk_discount_cents, xtra_discount_cents
           from receipt_lines where receipt_id = ? order by line_no""", (receipt_id,)).fetchall()
    return {
        "receipt": receipt,
        "lines": [{
            "article_no": l["article_no"], "raw_label": l["raw_label"], "qty": l["qty"],
            "is_weighed": bool(l["is_weighed"]), "unit_price_cents": round(l["unit_price_net_milli"] / 10),
            "amount_cents": l["amount_cents"], "bulk_discount_cents": l["bulk_discount_cents"],
            "xtra_discount_cents": l["xtra_discount_cents"],
        } for l in lines],
    }


@router.post("")
def upload_receipts(request: Request, files: list[UploadFile],
                    conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    """Plain def: PDF parsing, OCR and relearning are blocking work, so FastAPI runs this in a worker thread."""
    settings = request.app.state.settings
    extractor = request.app.state.extractor
    results: list[dict] = []
    new_ids: list[int] = []
    with tempfile.TemporaryDirectory() as tmp:
        for upload in files:
            name = Path(upload.filename or "upload.pdf").name
            data = upload.file.read(MAX_UPLOAD_BYTES + 1)
            if len(data) > MAX_UPLOAD_BYTES:
                results.append({"filename": name, "status": "failed", "reason": "file larger than 10 MB",
                                "receipt_id": None})
                continue
            suffix = _file_kind(data)
            if suffix is None:
                results.append({"filename": name, "status": "failed", "reason": "not a PDF or photo (JPG/PNG/WebP)",
                                "receipt_id": None})
                continue
            path = Path(tmp) / f"{len(results)}{suffix}"
            path.write_bytes(data)
            try:
                result = import_file(conn, path, settings.receipts_dir, extractor=extractor,
                                     ocr_reader=request.app.state.ocr_reader)
            except Exception as exc:  # one bad file must not sink the batch
                results.append({"filename": name, "status": "failed", "reason": f"error: {exc}", "receipt_id": None})
                continue
            if result.status in ("imported", "mismatch") and result.receipt_id:
                new_ids.append(result.receipt_id)
            results.append({"filename": name, "status": result.status, "reason": result.reason,
                            "receipt_id": result.receipt_id})
    if new_ids:
        learn(conn, articles_of_receipts(conn, new_ids))
    return results
