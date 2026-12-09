"""Product master from receipt lines, mapped to Colruyt's catalog (spec §6, plan Task A2).

Mapping runs in two steps: one batch call with our (commercial) article numbers, then one
search call per number the batch missed. Rows with mapping_status 'confirmed' are never
touched. A block stops the job, keeps what was mapped, and the next run resumes with the
products that are still unmapped once the backoff has expired.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Protocol, Sequence

from colruyt_intel.pricing.backoff import blocked_until, clear, record_block
from colruyt_intel.pricing.colruyt_api import BATCH_SIZE
from colruyt_intel.pricing.source import SourceBlocked

log = logging.getLogger(__name__)

EXACT_CONFIDENCE = 1.0
SEARCH_NUMBER_CONFIDENCE = 0.95
REVIEW_THRESHOLD = 0.8
# Food in these top categories keeps for months. Any other food category (Crémerie, Légumes et fruits,
# Boulangerie, Boucherie, an unknown new one...) counts as perishable: the safe default for bulk advice.
# Names in French (COLRUYT_LANG=fr, as seen in the real catalog on 2026-12-09) and Dutch.
SHELF_STABLE_CATEGORIES = frozenset({
    "Epicerie", "Conserves", "Boissons", "Biscuits/Chocolat/Confiserie", "Chips/Amuse-gueules",
    "Kruidenierswaren", "Conserven", "Dranken", "Koeken/Chocolade/Snoep", "Koekjes/Chocolade/Snoepgoed",
    "Chips/Borrelhapjes",
})
# Non-food top categories (never perishable). Used when re-deriving from stored rows, which lack IsFoodArticle.
NON_FOOD_CATEGORIES = frozenset({
    "Entretien/Ménage", "Soins pour le corps/Parfumerie", "Bébé", "Animaux", "Maison/Jardin",
    "Onderhoud/Huishouden", "Lichaamsverzorging/Parfumerie", "Baby", "Dieren", "Huis/Tuin",
})
FROZEN_CATEGORIES = frozenset({"Surgelés", "Diepvries"})
_KEEPS = SHELF_STABLE_CATEGORIES | NON_FOOD_CATEGORIES

_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?[a-z]*|[a-z]+")


class CatalogSource(Protocol):
    name: str

    def fetch_products(self, technical_article_nos: Sequence[str]) -> list[dict[str, Any]]: ...

    def search_products(self, term: str) -> list[dict[str, Any]]: ...


@dataclass(frozen=True)
class MappingReport:
    mapped_exact: int
    mapped_search: int
    needs_review: int
    unmatched: int
    blocked: bool
    remaining: int


def sync_products_from_receipts(conn: sqlite3.Connection) -> int:
    """One product per article_no, named after its latest receipt label. Returns new products."""
    latest: dict[int, str] = {}
    labels: dict[int, set[str]] = {}
    rows = conn.execute(
        """select l.article_no, l.raw_label from receipt_lines l join receipts r on r.id = l.receipt_id
           order by r.purchased_at, l.receipt_id, l.line_no"""
    )
    for article_no, raw_label in rows:
        latest[article_no] = raw_label
        labels.setdefault(article_no, set()).add(raw_label)

    existing = {r[0] for r in conn.execute("select article_no from products")}
    with conn:
        for article_no, name in latest.items():
            conn.execute(
                """insert into products (article_no, name) values (?, ?)
                   on conflict(article_no) do update set name = excluded.name""",
                (article_no, name),
            )
            product_id = conn.execute("select id from products where article_no = ?", (article_no,)).fetchone()[0]
            conn.executemany(
                "insert or ignore into label_aliases (raw_label, product_id) values (?, ?)",
                [(label, product_id) for label in sorted(labels[article_no])],
            )
    new = len(latest.keys() - existing)
    log.info("Synced %d products from receipts (%d new)", len(latest), new)
    return new


def map_products(
    conn: sqlite3.Connection,
    source: CatalogSource,
    *,
    now: datetime,
    clock: Callable[[], datetime] | None = None,
    limit: int | None = None,
) -> MappingReport:
    """Map unmapped receipt articles. `limit` caps how many are tried this run (the rest wait for the
    next run); `clock` gives the time of a block, so the backoff starts when Colruyt refused us."""
    until = blocked_until(conn, source.name)
    if until is not None and until > now:
        log.warning("%s is backing off until %s; mapping skipped", source.name, until)
        return MappingReport(0, 0, 0, 0, True, len(_unmapped(conn)))

    exact = search = review = unmatched = 0
    blocked = False
    pending = _unmapped(conn)[:limit] if limit is not None else _unmapped(conn)
    wanted = {article_no for article_no, _ in pending}
    try:
        for start in range(0, len(pending), BATCH_SIZE):
            chunk = pending[start:start + BATCH_SIZE]
            found = _match_batch(chunk, source.fetch_products([str(a) for a, _ in chunk]))
            for article_no, product in found.items():
                _store(conn, article_no, product, EXACT_CONFIDENCE)
                exact += 1

        for article_no, label in [(a, l) for a, l in _unmapped(conn) if a in wanted]:
            hits = source.search_products(str(article_no))
            if not hits:
                _set_unmatched(conn, article_no)
                unmatched += 1
                continue
            product, confidence = _best_hit(article_no, label, hits)
            _store(conn, article_no, product, confidence)
            if confidence >= REVIEW_THRESHOLD:
                search += 1
            else:
                review += 1
    except SourceBlocked as exc:
        record_block(conn, source.name, exc.status, exc.retry_after, clock() if clock else now)
        blocked = True
    else:
        clear(conn, source.name)

    report = MappingReport(exact, search, review, unmatched, blocked, len(_unmapped(conn)))
    log.info("Mapping done: %s", report)
    return report


def label_tokens(text: str) -> set[str]:
    """Lower-cased, accent-free tokens; sizes like 1l, 500g, 1.5l stay one token."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    plain = re.sub(r"(?<=\d),(?=\d)", ".", plain)
    return set(_TOKEN_RE.findall(plain))


def is_perishable(product: dict[str, Any]) -> bool:
    food = _flag(product, "IsFoodArticle", "isFoodArticle")
    frozen = _flag(product, "IsFrozenArticle", "isFrozenArticle")
    category = product.get("topCategoryName")
    return food and not frozen and category not in SHELF_STABLE_CATEGORIES


def refresh_perishable(conn: sqlite3.Connection) -> int:
    """Re-derive is_perishable from the stored category/frozen flag (repairs rows mapped with older rules)
    and drop pack-size variants of perishable products, which bulk advice must never use."""
    marks = ",".join("?" * len(_KEEPS))
    frozen_marks = ",".join("?" * len(FROZEN_CATEGORIES))
    with conn:
        conn.execute(f"update products set is_frozen = 1 where category in ({frozen_marks}) and coalesce(is_frozen, 0) = 0",
                     list(FROZEN_CATEGORIES))
        changed = conn.execute(
            f"""update products set is_perishable =
                    case when is_frozen = 1 or category in ({marks}) then 0 else 1 end
                where category is not null and mapping_status != 'ignored'
                  and coalesce(is_perishable, -1) != case when is_frozen = 1 or category in ({marks}) then 0 else 1 end""",
            [*_KEEPS, *_KEEPS]).rowcount
        conn.execute("delete from product_variants where product_id in (select id from products where is_perishable = 1)")
    return changed


def _flag(product: dict[str, Any], *keys: str) -> bool:
    return any(bool(product.get(k)) for k in keys)


def _unmapped(conn: sqlite3.Connection) -> list[tuple[int, str]]:
    rows = conn.execute(
        """select article_no, name from products
           where mapping_status = 'auto' and technical_article_no is null order by article_no"""
    )
    return [(r[0], r[1]) for r in rows]


def _match_batch(chunk: list[tuple[int, str]], products: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    by_commercial = {str(p.get("commercialArticleNumber")): p for p in products}
    by_technical = {str(p.get("technicalArticleNumber")): p for p in products}
    found: dict[int, dict[str, Any]] = {}
    for article_no, _ in chunk:
        product = by_commercial.get(str(article_no)) or by_technical.get(str(article_no))
        if product is not None:
            found[article_no] = product
    return found


def _best_hit(article_no: int, label: str, hits: list[dict[str, Any]]) -> tuple[dict[str, Any], float]:
    for hit in hits:
        if str(hit.get("commercialArticleNumber")) == str(article_no):
            return hit, SEARCH_NUMBER_CONFIDENCE
    wanted = label_tokens(label)
    scored = [(_overlap(wanted, label_tokens(h.get("LongName") or h.get("name") or "")), h) for h in hits]
    score, best = max(scored, key=lambda s: s[0])  # max keeps the first (most relevant) on ties
    return best, score


def _overlap(wanted: set[str], have: set[str]) -> float:
    if not wanted:
        return 0.0
    return round(len(wanted & have) / len(wanted), 3)


def _store(conn: sqlite3.Connection, article_no: int, product: dict[str, Any], confidence: float) -> None:
    with conn:
        conn.execute(
            """update products set technical_article_no = ?, content = ?, measurement_unit = ?,
               category = ?, is_perishable = ?, is_frozen = ?, image_url = ?, catalog_name = ?, mapping_confidence = ?
               where article_no = ? and mapping_status = 'auto'""",
            (
                str(product["technicalArticleNumber"]),
                product.get("content"),
                (product.get("price") or {}).get("measurementUnit"),
                product.get("topCategoryName"),
                int(is_perishable(product)),
                int(_flag(product, "IsFrozenArticle", "isFrozenArticle")),
                product.get("thumbNail") or product.get("fullImage"),
                product.get("LongName") or product.get("name"),
                confidence,
                article_no,
            ),
        )


def _set_unmatched(conn: sqlite3.Connection, article_no: int) -> None:
    with conn:
        conn.execute(
            "update products set mapping_status = 'unmatched' where article_no = ? and mapping_status = 'auto'",
            (article_no,),
        )
