"""Review mappings: list uncertain/unmatched products, fetch candidates, confirm/ignore/set."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from colruyt_intel.api.deps import get_conn
from colruyt_intel.catalog.mapping import REVIEW_THRESHOLD
from colruyt_intel.pricing.backoff import blocked_until, record_block
from colruyt_intel.pricing.source import SourceBlocked

router = APIRouter(prefix="/api/mappings")


class MappingAction(BaseModel):
    action: Literal["confirm", "ignore", "set"]
    technical_article_no: str | None = None
    name: str | None = None
    content: str | None = None


@router.get("/review")
def review(conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    rows = conn.execute(
        """select p.id, p.article_no, p.name, p.mapping_status, p.mapping_confidence, p.technical_article_no,
                  p.catalog_name,
                  (select count(distinct receipt_id) from receipt_lines l where l.article_no = p.article_no) as trips
           from products p
           where p.mapping_status = 'unmatched'
              or (p.mapping_status = 'auto' and p.technical_article_no is not null and p.mapping_confidence < ?)
           order by trips desc, p.name""", (REVIEW_THRESHOLD,)).fetchall()
    return [{
        "product_id": r["id"], "article_no": r["article_no"], "name": r["name"], "trips": r["trips"],
        "status": "unmatched" if r["mapping_status"] == "unmatched" else "review",
        "confidence": r["mapping_confidence"], "technical_article_no": r["technical_article_no"],
        "catalog_name": r["catalog_name"],
    } for r in rows]


@router.get("/{product_id}/candidates")
def candidates(product_id: int, request: Request, q: str | None = None,
               conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    p = conn.execute("select article_no, name from products where id = ?", (product_id,)).fetchone()
    if p is None:
        raise HTTPException(404, "product not found")
    source = request.app.state.source_factory(request.app.state.settings)
    try:
        until = blocked_until(conn, source.name)
        now = datetime.now(timezone.utc)
        if until is not None and until > now:
            raise HTTPException(503, f"Colruyt refused requests earlier; waiting until {until:%H:%M} UTC before asking again")
        try:
            hits = source.search_products(q or str(p["article_no"]))
        except SourceBlocked as exc:
            record_block(conn, source.name, exc.status, exc.retry_after, datetime.now(timezone.utc))
            raise HTTPException(503, f"Colruyt is refusing requests right now (HTTP {exc.status}); try later") from exc
    finally:
        source.close()
    out = []
    for h in hits:
        price = (h.get("price") or {}).get("basicPrice")
        out.append({"technical_article_no": str(h["technicalArticleNumber"]),
                    "name": h.get("LongName") or h.get("name") or "",
                    "content": h.get("content"),
                    "price_cents": round(float(price) * 100) if price is not None else None})
    return out


@router.post("/{product_id}")
def set_mapping(product_id: int, body: MappingAction, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    if conn.execute("select 1 from products where id = ?", (product_id,)).fetchone() is None:
        raise HTTPException(404, "product not found")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with conn:
        if body.action == "confirm":
            conn.execute("update products set mapping_status = 'confirmed', confirmed_at = ? where id = ?",
                         (now, product_id))
        elif body.action == "ignore":
            conn.execute("update products set mapping_status = 'ignored', confirmed_at = ? where id = ?",
                         (now, product_id))
        else:
            if not body.technical_article_no:
                raise HTTPException(422, "technical_article_no is required for action 'set'")
            conn.execute(
                """update products set technical_article_no = ?, mapping_status = 'confirmed', mapping_confidence = 1.0,
                   confirmed_at = ?, content = ?, catalog_name = ?, category = null, is_perishable = null,
                   is_frozen = null, image_url = null where id = ?""",
                (body.technical_article_no, now, body.content, body.name, product_id))
            conn.execute("delete from product_variants where product_id = ?", (product_id,))
    return {"ok": True}
