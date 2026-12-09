import json
from datetime import datetime, timedelta, timezone

from colruyt_intel.catalog.mapping import (
    MappingReport,
    label_tokens,
    map_products,
    sync_products_from_receipts,
)
from colruyt_intel.pricing.backoff import blocked_until
from colruyt_intel.pricing.source import SourceBlocked
from tests.conftest import FIXTURES

NOW = datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc)
PRODUCTS = json.loads((FIXTURES / "colruyt_products.json").read_text())["products"]
YOGHURT, FROZEN, BANANA = PRODUCTS
SEARCH_YOGHURT = json.loads((FIXTURES / "colruyt_search.json").read_text())["products"][0]


def product_like(base, **changes):
    return {**base, **changes}


class FakeSource:
    name = "colruyt-api"

    def __init__(self, batch=(), search=None, block_on_search=None):
        self.batch = list(batch)
        self.search = search or {}  # term -> list of raw products
        self.block_on_search = block_on_search  # term that raises SourceBlocked
        self.batch_calls: list[list[str]] = []
        self.search_calls: list[str] = []

    def fetch_products(self, nos):
        self.batch_calls.append(list(nos))
        return [p for p in self.batch
                if p["commercialArticleNumber"] in nos or p["technicalArticleNumber"] in nos]

    def search_products(self, term):
        self.search_calls.append(term)
        if term == self.block_on_search:
            raise SourceBlocked(456)
        return self.search.get(term, [])


_receipt_seq = 0


def add_receipt(conn, day, lines):
    """lines: [(article_no, raw_label, qty)]"""
    global _receipt_seq
    _receipt_seq += 1
    with conn:
        rid = conn.execute(
            """insert into receipts (file_sha256, natural_key, purchased_at, store_name,
               total_merchandise_cents, paid_cents, status, parser_version, imported_at)
               values (?, ?, ?, 'Test', 0, 0, 'ok', 'test', ?)""",
            (f"sha{_receipt_seq}", f"nk{_receipt_seq}", f"{day}T10:00", f"{day}T12:00"),
        ).lastrowid
        for i, (art, label, qty) in enumerate(lines, 1):
            conn.execute(
                """insert into receipt_lines (receipt_id, line_no, article_no, raw_label, qty,
                   unit_price_net_milli, list_unit_price_milli, amount_cents)
                   values (?, ?, ?, ?, ?, 1000, 1000, 100)""",
                (rid, i, art, label, qty),
            )


def product(conn, article_no):
    return conn.execute("select * from products where article_no = ?", (article_no,)).fetchone()


def seed(conn, *articles):
    add_receipt(conn, "2026-06-12", [(a, label, 1) for a, label in articles])
    sync_products_from_receipts(conn)


def test_sync_creates_one_product_per_article_with_latest_label(conn):
    add_receipt(conn, "2026-06-19", [(26168, "EVERYDAY yaourt entier Brique 1L", 2), (29750, "concombre", 1)])
    add_receipt(conn, "2026-06-12", [(26168, "EVERYDAY yaourt entier Briq 1L", 1)])
    assert sync_products_from_receipts(conn) == 2
    assert product(conn, 26168)["name"] == "EVERYDAY yaourt entier Brique 1L"
    assert product(conn, 26168)["mapping_status"] == "auto"
    aliases = {r[0] for r in conn.execute(
        "select raw_label from label_aliases join products p on p.id = product_id where p.article_no = 26168")}
    assert aliases == {"EVERYDAY yaourt entier Brique 1L", "EVERYDAY yaourt entier Briq 1L"}

    add_receipt(conn, "2026-06-26", [(26168, "EVERYDAY yaourt 1L", 1), (17691, "EVERYDAY Lait entier brique 1L", 12)])
    assert sync_products_from_receipts(conn) == 1
    assert product(conn, 26168)["name"] == "EVERYDAY yaourt 1L"
    assert conn.execute("select count(*) from products").fetchone()[0] == 3


def test_exact_batch_match_maps_with_confidence_1(conn):
    seed(conn, (26168, "EVERYDAY yaourt entier Brique 1L"), (12345, "BONI frites 1kg"))
    src = FakeSource(batch=[YOGHURT, FROZEN])
    report = map_products(conn, src, now=NOW)
    assert report == MappingReport(mapped_exact=2, mapped_search=0, needs_review=0, unmatched=0,
                                   blocked=False, remaining=0)
    assert src.search_calls == []
    y = product(conn, 26168)
    assert (y["technical_article_no"], y["content"], y["measurement_unit"], y["category"],
            y["mapping_confidence"], y["mapping_status"]) == ("26168", "1L", "L", "Zuivel", 1.0, "auto")
    # matched on commercialArticleNumber; the technical number differs and is stored as str
    assert product(conn, 12345)["technical_article_no"] == "500123"


def test_search_match_on_commercial_number(conn):
    seed(conn, (26168, "EVERYDAY yaourt entier Brique 1L"))
    other = product_like(SEARCH_YOGHURT, technicalArticleNumber="99999", commercialArticleNumber="11111",
                         LongName="BONI yoghurt 1L")
    src = FakeSource(search={"26168": [other, SEARCH_YOGHURT]})
    report = map_products(conn, src, now=NOW)
    assert (report.mapped_search, report.needs_review, report.remaining) == (1, 0, 0)
    assert src.batch_calls == [["26168"]]
    assert src.search_calls == ["26168"]
    y = product(conn, 26168)
    assert (y["technical_article_no"], y["mapping_confidence"], y["category"]) == ("26168", 0.95, "Zuivel")


def test_low_overlap_needs_review(conn):
    seed(conn, (26168, "EVERYDAY yaourt entier Brique 1L"))
    choco = product_like(SEARCH_YOGHURT, technicalArticleNumber="777", commercialArticleNumber="778",
                         LongName="BONI chocolademelk 1L")
    close = product_like(SEARCH_YOGHURT, technicalArticleNumber="555", commercialArticleNumber="556",
                         LongName="EVERYDAY yaourt Brique 500g")
    src = FakeSource(search={"26168": [choco, close]})
    report = map_products(conn, src, now=NOW)
    assert (report.mapped_search, report.needs_review) == (0, 1)
    y = product(conn, 26168)
    # label tokens: everyday yaourt entier brique 1l -> 3 of 5 found in the closer name
    assert (y["technical_article_no"], y["mapping_confidence"], y["mapping_status"]) == ("555", 0.6, "auto")


def test_label_tokens_strip_accents_and_keep_units():
    assert label_tokens("EVERYDAY Cacahuètes grillées 1,5L 500g") == {"everyday", "cacahuetes", "grillees", "1.5l", "500g"}


def test_no_hit_is_unmatched(conn):
    seed(conn, (424242, "parking ticket"))
    src = FakeSource()
    report = map_products(conn, src, now=NOW)
    assert (report.unmatched, report.remaining) == (1, 0)
    assert product(conn, 424242)["mapping_status"] == "unmatched"
    # unmatched products are not retried on the next run
    map_products(conn, src, now=NOW)
    assert src.search_calls == ["424242"]


def test_confirmed_mapping_is_never_overwritten(conn):
    seed(conn, (26168, "EVERYDAY yaourt entier Brique 1L"))
    with conn:
        conn.execute("""update products set technical_article_no = '123', mapping_status = 'confirmed',
                        mapping_confidence = 1.0, category = 'Mine' where article_no = 26168""")
    src = FakeSource(batch=[YOGHURT], search={"26168": [SEARCH_YOGHURT]})
    report = map_products(conn, src, now=NOW)
    assert report.mapped_exact == 0 and src.batch_calls == [] and src.search_calls == []
    y = product(conn, 26168)
    assert (y["technical_article_no"], y["category"], y["mapping_status"]) == ("123", "Mine", "confirmed")


def test_block_keeps_progress_and_resumes_after_backoff(conn):
    seed(conn, (26168, "EVERYDAY yaourt entier Brique 1L"), (111, "item one"), (222, "item two"))
    hit_111 = product_like(SEARCH_YOGHURT, technicalArticleNumber="1110", commercialArticleNumber="111")
    hit_222 = product_like(SEARCH_YOGHURT, technicalArticleNumber="2220", commercialArticleNumber="222")
    src = FakeSource(batch=[YOGHURT], search={"111": [hit_111], "222": [hit_222]}, block_on_search="111")

    report = map_products(conn, src, now=NOW)
    assert report.blocked is True
    assert (report.mapped_exact, report.remaining) == (1, 2)
    assert product(conn, 26168)["technical_article_no"] == "26168"  # progress kept
    assert blocked_until(conn, "colruyt-api") == NOW + timedelta(hours=1)
    assert src.search_calls == ["111"]  # stopped at the block

    # Before the backoff expires: no calls at all.
    report = map_products(conn, src, now=NOW + timedelta(minutes=30))
    assert report.blocked is True and report.remaining == 2
    assert len(src.batch_calls) == 1 and src.search_calls == ["111"]

    # After it expires: resumes with the unmapped ones only, and clears the backoff.
    src.block_on_search = None
    report = map_products(conn, src, now=NOW + timedelta(minutes=61))
    assert report == MappingReport(0, 2, 0, 0, False, 0)
    assert src.batch_calls[-1] == ["111", "222"]
    assert product(conn, 222)["technical_article_no"] == "2220"
    assert blocked_until(conn, "colruyt-api") is None


def test_dairy_is_perishable_frozen_is_not(conn):
    seed(conn, (26168, "yaourt"), (12345, "frites"), (4100, "bananes"), (5000, "pates"), (6000, "savon"),
         (7000, "mystere"))
    pasta = product_like(YOGHURT, technicalArticleNumber="5000", commercialArticleNumber="5000",
                         topCategoryName="Kruidenierswaren")
    soap = product_like(YOGHURT, technicalArticleNumber="6000", commercialArticleNumber="6000",
                        topCategoryName="Verzorging", IsFoodArticle=False)
    unknown = product_like(YOGHURT, technicalArticleNumber="7000", commercialArticleNumber="7000",
                           topCategoryName=None)
    map_products(conn, FakeSource(batch=[YOGHURT, FROZEN, BANANA, pasta, soap, unknown]), now=NOW)
    perishable = {a: product(conn, a)["is_perishable"] for a in (26168, 12345, 4100, 5000, 6000, 7000)}
    assert perishable == {26168: 1, 12345: 0, 4100: 1, 5000: 0, 6000: 0, 7000: 1}


def test_search_response_flags_are_read_too(conn):
    """The search endpoint spells the food/frozen flags in lower camel case."""
    seed(conn, (26168, "EVERYDAY yaourt entier Brique 1L"))
    map_products(conn, FakeSource(search={"26168": [SEARCH_YOGHURT]}), now=NOW)
    assert product(conn, 26168)["is_perishable"] == 1


def test_backoff_starts_when_the_block_happens_not_when_the_run_started(conn):
    seed(conn, (111, "item one"))
    src = FakeSource(search={}, block_on_search="111")
    blocked_at = NOW + timedelta(minutes=11)
    map_products(conn, src, now=NOW, clock=lambda: blocked_at)
    assert blocked_until(conn, "colruyt-api") == blocked_at + timedelta(hours=1)


def test_limit_caps_products_handled_per_run(conn):
    seed(conn, (111, "item one"), (222, "item two"), (333, "item three"))
    hits = {str(n): [product_like(SEARCH_YOGHURT, technicalArticleNumber=f"{n}0", commercialArticleNumber=str(n))]
            for n in (111, 222, 333)}
    src = FakeSource(search=hits)
    report = map_products(conn, src, now=NOW, limit=2)
    assert src.batch_calls == [["111", "222"]]
    assert src.search_calls == ["111", "222"]
    assert (report.mapped_search, report.remaining) == (2, 1)


def test_mapping_stores_frozen_flag_and_image(conn):
    seed(conn, (26168, "yaourt"), (12345, "frites"))
    map_products(conn, FakeSource(batch=[YOGHURT, FROZEN]), now=NOW)
    assert (product(conn, 26168)["is_frozen"], product(conn, 12345)["is_frozen"]) == (0, 1)
    assert product(conn, 26168)["image_url"] == YOGHURT.get("thumbNail")


def _p(category, food=True, frozen=False):
    return {"topCategoryName": category, "IsFoodArticle": food, "IsFrozenArticle": frozen}


def test_french_fresh_categories_are_perishable():
    from colruyt_intel.catalog.mapping import is_perishable
    for cat in ("Crémerie", "Légumes et fruits", "Boulangerie/Petit-déjeuner", "Boucherie", "Something new"):
        assert is_perishable(_p(cat)) is True, cat


def test_shelf_stable_frozen_and_non_food_are_not_perishable():
    from colruyt_intel.catalog.mapping import is_perishable
    for cat in ("Epicerie", "Conserves", "Boissons", "Biscuits/Chocolat/Confiserie", "Chips/Amuse-gueules",
                "Kruidenierswaren", "Dranken"):
        assert is_perishable(_p(cat)) is False, cat
    assert is_perishable(_p("Surgelés", frozen=True)) is False
    assert is_perishable(_p("Entretien/Ménage", food=False)) is False


def test_refresh_perishable_repairs_stored_rows_and_drops_their_variants(conn):
    from colruyt_intel.catalog.mapping import refresh_perishable
    seed(conn, (26168, "yaourt"), (13028, "huile"), (12345, "frites"))
    with conn:
        conn.execute("update products set category='Crémerie', is_perishable=0, is_frozen=0 where article_no=26168")
        conn.execute("update products set category='Epicerie', is_perishable=1, is_frozen=0 where article_no=13028")
        conn.execute("update products set category='Surgelés', is_perishable=0, is_frozen=1 where article_no=12345")
        yid = product(conn, 26168)["id"]
        conn.execute("insert into product_variants (product_id, technical_article_no, name) values (?, '999', 'yaourt 1kg')", (yid,))
    refresh_perishable(conn)
    assert [product(conn, a)["is_perishable"] for a in (26168, 13028, 12345)] == [1, 0, 0]
    assert conn.execute("select count(*) from product_variants").fetchone()[0] == 0


def test_refresh_keeps_non_food_categories_non_perishable(conn):
    from colruyt_intel.catalog.mapping import refresh_perishable
    seed(conn, (33516, "papier toilette"), (40413, "shampoing"))
    with conn:
        conn.execute("update products set category='Entretien/Ménage', is_perishable=0, is_frozen=0 where article_no=33516")
        conn.execute("update products set category='Soins pour le corps/Parfumerie', is_perishable=0, is_frozen=0 where article_no=40413")
    refresh_perishable(conn)
    assert [product(conn, a)["is_perishable"] for a in (33516, 40413)] == [0, 0]


def test_refresh_treats_frozen_category_as_frozen(conn):
    from colruyt_intel.catalog.mapping import refresh_perishable
    seed(conn, (12345, "frites"))
    with conn:
        conn.execute("update products set category='Surgelés', is_perishable=1, is_frozen=null")
    refresh_perishable(conn)
    assert (product(conn, 12345)["is_perishable"], product(conn, 12345)["is_frozen"]) == (0, 1)


def test_mapping_stores_the_catalog_name(conn):
    seed(conn, (26168, "yaourt"))
    map_products(conn, FakeSource(batch=[YOGHURT]), now=NOW)
    assert product(conn, 26168)["catalog_name"] == YOGHURT["LongName"]
