"""Pack-size variants for bulk advice: other sizes of the same product (same brand and category).

A few products are searched per crawl (non-perishable, bought weekly/biweekly/monthly, not searched
yet); hits go into product_variants, and the crawler fetches their prices nightly from then on.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime
from typing import Any, Protocol

log = logging.getLogger(__name__)

CADENCES = ("weekly", "biweekly", "monthly")

# unit -> (normalised unit, factor)
_UNITS = {
    "kg": ("KG", 1.0), "g": ("KG", 0.001), "gr": ("KG", 0.001),
    "l": ("L", 1.0), "dl": ("L", 0.1), "cl": ("L", 0.01), "ml": ("L", 0.001),
    "st": ("ST", 1.0), "stuk": ("ST", 1.0), "stuks": ("ST", 1.0),
}
_CONTENT_RE = re.compile(
    r"^\s*(?:(\d+)\s*x\s*)?(\d+(?:[.,]\d+)?)\s*(kg|gr|g|dl|cl|ml|l|stuks|stuk|st)\s*$", re.IGNORECASE)
_SIZE_IN_NAME_RE = re.compile(
    r"(?<!\w)(?:\d+\s*x\s*)?\d+(?:[.,]\d+)?\s*(?:kg|gr|g|dl|cl|ml|l|stuks|stuk|st|sc|pc|pcs)(?!\w)", re.IGNORECASE)


class SearchSource(Protocol):
    def search_products(self, term: str) -> list[dict[str, Any]]: ...


def parse_content(content: str | None) -> tuple[float | None, str | None]:
    """"6x1L" -> (6.0, "L"), "500g" -> (0.5, "KG"), "10st" -> (10.0, "ST"); anything else -> (None, None)."""
    match = _CONTENT_RE.match(content or "")
    if not match:
        return None, None
    count, amount, unit = match.groups()
    norm, factor = _UNITS[unit.lower()]
    return int(count or 1) * float(amount.replace(",", ".")) * factor, norm


def name_without_size(name: str) -> str:
    return " ".join(_SIZE_IN_NAME_RE.sub(" ", name).split())


def discover_variants(conn: sqlite3.Connection, source: SearchSource, crawled: dict[str, dict[str, Any]], *,
                      now: datetime, limit: int) -> int:
    """Search up to `limit` products that were crawled this run; returns the number of variants stored.

    A product is marked checked (variants_checked_at) after its search, with or without hits.
    """
    if limit <= 0:
        return 0
    rows = conn.execute(
        f"""select p.id, p.technical_article_no from products p join product_patterns pp on pp.product_id = p.id
            where p.technical_article_no is not null and p.mapping_status != 'ignored' and p.is_perishable = 0
              and p.variants_checked_at is null and pp.cadence in ({",".join("?" * len(CADENCES))})
            order by pp.trips desc, p.id""",
        CADENCES,
    ).fetchall()
    todo = [(pid, tech) for pid, tech in rows if tech in crawled][:limit]
    stored = 0
    for product_id, tech in todo:
        base = crawled[tech]
        term = " ".join(f"{base.get('brand') or ''} {name_without_size(base.get('name') or '')}".split())
        hits = source.search_products(term)
        keep = [h for h in hits if _is_variant(base, h)]
        with conn:
            for hit in keep:
                size, unit = parse_content(hit.get("content"))
                conn.execute(
                    """insert into product_variants (product_id, technical_article_no, name, content, unit_size, unit)
                       values (?, ?, ?, ?, ?, ?)
                       on conflict(product_id, technical_article_no) do update set name = excluded.name,
                       content = excluded.content, unit_size = excluded.unit_size, unit = excluded.unit""",
                    (product_id, str(hit["technicalArticleNumber"]), hit.get("LongName") or hit.get("name"),
                     hit.get("content"), size, unit),
                )
            conn.execute("update products set variants_checked_at = ? where id = ?",
                         (now.isoformat(timespec="seconds"), product_id))
        stored += len(keep)
        log.info("Variants for %s (%r): %d of %d hits kept", tech, term, len(keep), len(hits))
    return stored


def _is_variant(base: dict[str, Any], hit: dict[str, Any]) -> bool:
    return (
        str(hit.get("technicalArticleNumber")) != str(base.get("technicalArticleNumber"))
        and (hit.get("brand") or "").casefold() == (base.get("brand") or "").casefold()
        and hit.get("topCategoryName") == base.get("topCategoryName")
        and (hit.get("content") or "").replace(" ", "").casefold()
        != (base.get("content") or "").replace(" ", "").casefold()
    )
