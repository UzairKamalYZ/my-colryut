"""Plain-text summary of what's in the DB after an import."""
from __future__ import annotations

import sqlite3
from collections import Counter
from datetime import datetime
from statistics import median

from colruyt_intel.ingest.importer import ImportResult

MONTHS = "janv févr mars avr mai juin juil août sept oct nov déc".split()


def eur(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(cents), 100)
    return f"{sign}€ {whole:,}".replace(",", ".") + f",{frac:02d}"


def _d(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def median_gap_days(moments: list[datetime]) -> float | None:
    """Median gap between trips in calendar days (Fri 09:56 → next Fri 09:17 = 7)."""
    days = sorted({m.date() for m in moments})
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    return median(gaps) if gaps else None


def format_summary(conn: sqlite3.Connection, results: list[ImportResult]) -> str:
    out: list[str] = []
    counts = Counter(r.status for r in results)
    out.append("Import")
    out.append("  " + "  ".join(f"{s}: {counts.get(s, 0)}" for s in ("imported", "duplicate", "mismatch", "failed")))
    for r in results:
        if r.status in ("failed", "mismatch"):
            out.append(f"  {r.status.upper()} {r.path.name}: {r.reason}")

    receipts = conn.execute("select * from receipts order by purchased_at").fetchall()
    if not receipts:
        out.append("No receipts in the database yet.")
        return "\n".join(out)

    first, last = _d(receipts[0]["purchased_at"]), _d(receipts[-1]["purchased_at"])
    total = sum(r["paid_cents"] for r in receipts)
    out.append("")
    out.append(f"Database: {len(receipts)} receipts, {first:%d/%m/%Y} → {last:%d/%m/%Y}, total paid {eur(total)}")
    flagged = [r for r in receipts if r["status"] != "ok"]
    if flagged:
        out.append(f"  {len(flagged)} receipt(s) flagged for review: "
                   + ", ".join(f"{_d(r['purchased_at']):%d/%m} ({eur(r['mismatch_cents'])})" for r in flagged))

    out.append("")
    out.append("Trips per store")
    for name, n in Counter(r["store_name"] for r in receipts).most_common():
        out.append(f"  {n:3}  {name}")

    out.append("")
    out.append("Spend per month")
    per_month: dict[str, list[int]] = {}
    for r in receipts:
        d = _d(r["purchased_at"])
        per_month.setdefault(f"{MONTHS[d.month - 1]} {d.year}", []).append(r["paid_cents"])
    for month, amounts in per_month.items():
        out.append(f"  {month:10} {len(amounts):2} trips  {eur(sum(amounts)):>12}")

    lines = conn.execute(
        """select l.article_no, l.raw_label, l.list_unit_price_milli, l.qty, l.is_weighed, r.purchased_at, r.id
           from receipt_lines l join receipts r on r.id = l.receipt_id order by r.purchased_at""").fetchall()
    articles: dict[int, dict] = {}
    for l in lines:
        a = articles.setdefault(l["article_no"], {"label": l["raw_label"], "trips": {}, "qty": 0.0,
                                                  "weighed": bool(l["is_weighed"])})
        a["trips"][l["id"]] = _d(l["purchased_at"])
        a["qty"] += l["qty"]
        a["last_price"] = l["list_unit_price_milli"]
        a["label"] = l["raw_label"]
    out.append("")
    out.append(f"Products: distinct articles: {len(articles)}, "
               f"bought on 3+ trips: {sum(1 for a in articles.values() if len(a['trips']) >= 3)}")
    out.append("  Top 20 by number of trips")
    out.append(f"  {'art':>6}  {'label':42} {'trips':>5} {'qty':>7} {'median gap':>10} {'last price':>11}")
    ranked = sorted(articles.items(), key=lambda kv: (-len(kv[1]["trips"]), kv[1]["label"]))[:20]
    for art, a in ranked:
        dates = sorted(a["trips"].values())
        median_gap = median_gap_days(dates)
        gap = f"{median_gap:.0f} d" if median_gap is not None else "-"
        qty = f"{a['qty']:.2f}kg" if a["weighed"] else f"{a['qty']:.0f}"
        price = eur(round(a["last_price"] / 10)) + ("/kg" if a["weighed"] else "")
        out.append(f"  {art:>6}  {a['label'][:42]:42} {len(dates):>5} {qty:>7} {gap:>10} {price:>11}")
    return "\n".join(out)
