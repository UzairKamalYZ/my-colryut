"""Products: list and detail (prices are filled in by the pricing layer when available)."""
from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request

from colruyt_intel.api.deps import get_conn
from colruyt_intel.pricing.prices import current_prices

router = APIRouter(prefix="/api/products")


def _mapping_label(row: sqlite3.Row, threshold: float = 0.8) -> str:
    if row["mapping_status"] in ("confirmed", "ignored", "unmatched"):
        return row["mapping_status"]
    if row["technical_article_no"] is None:
        return "pending"
    return "review" if (row["mapping_confidence"] or 0) < threshold else "ok"


@router.get("")
def list_products(request: Request, q: str | None = None, cadence: str | None = None,
                  conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    prices = current_prices(conn, today=request.app.state.today())
    sql = """select p.*, pp.cadence, pp.trips, pp.last_bought, pp.runs_out_on,
                    exists(select 1 from receipt_lines l where l.article_no = p.article_no and l.is_weighed) as weighed
             from products p left join product_patterns pp on pp.product_id = p.id where 1 = 1"""
    args: list = []
    if q:
        sql += " and (p.name like ? or cast(p.article_no as text) = ?)"
        args += [f"%{q}%", q]
    if cadence:
        sql += " and pp.cadence = ?"
        args.append(cadence)
    sql += " order by coalesce(pp.trips, 0) desc, p.name"
    out = []
    for r in conn.execute(sql, args).fetchall():
        cp = prices.get(r["id"])
        out.append({
            "id": r["id"], "article_no": r["article_no"], "name": r["name"], "cadence": r["cadence"],
            "trips": r["trips"], "last_bought": r["last_bought"], "runs_out_on": r["runs_out_on"],
            "price_cents": cp.price_cents if cp else None, "unit": "kg" if r["weighed"] else "pc",
            "promo_active": bool(cp and cp.promo_active), "image_url": r["image_url"],
            "mapping": _mapping_label(r),
        })
    return out


@router.get("/{product_id}")
def product_detail(product_id: int, request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    p = conn.execute("select * from products where id = ?", (product_id,)).fetchone()
    if p is None:
        raise HTTPException(404, "product not found")
    pattern = conn.execute("select * from product_patterns where product_id = ?", (product_id,)).fetchone()
    receipt_prices = conn.execute(
        """select substr(r.purchased_at, 1, 10) as date, l.list_unit_price_milli, l.qty
           from receipt_lines l join receipts r on r.id = l.receipt_id
           where l.article_no = ? order by r.purchased_at""", (p["article_no"],)).fetchall()
    tech = p["technical_article_no"] or ""
    snapshots = conn.execute(
        """select crawl_day as date, price_cents, unit_price_cents, promo_active, promo_text
           from price_snapshots where technical_article_no = ? order by crawl_day""", (tech,)).fetchall()
    changes = conn.execute(
        """select substr(changed_at, 1, 10) as date, field, old_value, new_value, delta_cents, delta_pct
           from price_changes where technical_article_no = ? order by changed_at""", (tech,)).fetchall()

    cp = current_prices(conn, today=request.app.state.today()).get(product_id)
    product = {k: p[k] for k in ("id", "article_no", "name", "technical_article_no", "content", "measurement_unit",
                                 "category", "is_perishable", "image_url", "mapping_status", "mapping_confidence")}
    product["mapping"] = _mapping_label(p)
    weighed = conn.execute("select exists(select 1 from receipt_lines where article_no = ? and is_weighed)",
                           (p["article_no"],)).fetchone()[0]
    product["unit"] = "kg" if weighed else "pc"
    product["price_cents"] = cp.price_cents if cp else None
    product["promo_active"] = bool(cp and cp.promo_active)
    pat = None
    if pattern is not None:
        pat = {k: pattern[k] for k in pattern.keys() if k != "explanation"}
        pat["explanation"] = json.loads(pattern["explanation"] or "{}")
    return {
        "product": product,
        "pattern": pat,
        "receipt_prices": [{"date": r["date"], "unit_price_cents": round(r["list_unit_price_milli"] / 10),
                            "qty": r["qty"]} for r in receipt_prices],
        "snapshots": [{**dict(s), "promo_active": bool(s["promo_active"])} for s in snapshots],
        "changes": [dict(c) for c in changes],
        "current_price": None if cp is None else {
            "price_cents": cp.price_cents, "unit_price_cents": cp.unit_price_cents, "unit": cp.unit,
            "promo_active": cp.promo_active, "promo_text": cp.promo_text,
            "promo_end": cp.promo_end.isoformat() if cp.promo_end else None,
            "source": cp.source, "as_of": cp.as_of.isoformat()},
    }
