import copy
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from colruyt_intel.pricing.backoff import blocked_until
from colruyt_intel.pricing.crawler import CrawlReport, promo_from_product, run_crawl
from colruyt_intel.pricing.source import SourceBlocked
from tests.seed import add_product, add_snapshot
from tests.test_colruyt_api import PRODUCTS, FakeColruyt, make_source

UTC = timezone.utc
DAY1 = datetime(2026, 12, 7, 2, 0, 5, tzinfo=UTC)
DAY2 = datetime(2026, 12, 8, 2, 0, 5, tzinfo=UTC)


def prod(tech, price, *, content="1L", brand="EVERYDAY", name="yoghurt vol Brik", category="Zuivel",
         unit_price=None, unit="L", promo=False, **extra):
    return {
        "technicalArticleNumber": tech, "commercialArticleNumber": tech, "name": name, "brand": brand,
        "content": content, "LongName": f"{brand} {name} {content}".strip(), "topCategoryName": category,
        "price": {"basicPrice": price / 100, "measurementUnitPrice": (unit_price or price) / 100,
                  "measurementUnit": unit, "isPromoActive": "Y" if promo else "N"},
        "isPriceAvailable": True, "isAvailable": True, "inPromo": promo, **extra,
    }


class StubSource:
    name = "colruyt-api"

    def __init__(self, products, search=None):
        self.products = {p["technicalArticleNumber"]: p for p in products}
        self.search = search or {}
        self.fetched: list[list[str]] = []
        self.searched: list[str] = []
        self.error: Exception | None = None
        self.search_error: Exception | None = None

    def fetch_products(self, nos):
        self.fetched.append(list(nos))
        if self.error:
            raise self.error
        return [copy.deepcopy(self.products[n]) for n in nos if n in self.products]

    def search_products(self, term):
        self.searched.append(term)
        if self.search_error:
            raise self.search_error
        return copy.deepcopy(self.search.get(term, []))

    def set_price(self, tech, cents):
        self.products[tech]["price"]["basicPrice"] = cents / 100
        self.products[tech]["price"]["measurementUnitPrice"] = cents / 100


def crawl(conn, source, now, **kw):
    kw.setdefault("variant_searches", 0)
    return run_crawl(conn, source, place_id=474, now=now, **kw)


def snapshots(conn):
    return conn.execute(
        "select technical_article_no, crawl_day, price_cents, promo_active, promo_text, promo_end, product_id"
        " from price_snapshots order by technical_article_no, crawl_day").fetchall()


def changes(conn):
    return [tuple(r) for r in conn.execute(
        "select technical_article_no, field, old_value, new_value, delta_cents, delta_pct, changed_at"
        " from price_changes order by id")]


@pytest.fixture
def yog(conn):
    return add_product(conn, 26168, tech="26168")


def test_crawl_writes_one_snapshot_per_product_and_run_rows(conn, yog):
    src = StubSource([prod("26168", 149)])
    report = crawl(conn, src, DAY1)
    assert report == CrawlReport(run_id=report.run_id, status="ok", products_ok=1, products_failed=0, changes=0,
                                 blocked=False)
    assert [tuple(r) for r in snapshots(conn)] == [("26168", "2026-12-07", 149, 0, None, None, yog)]
    run = conn.execute("select * from crawl_runs").fetchone()
    assert (run["status"], run["trigger"], run["started_at"], run["blocked"]) == \
        ("ok", "schedule", "2026-12-07T02:00:05+00:00", 0)
    assert run["finished_at"] is not None
    site = conn.execute("select * from crawl_run_sites").fetchone()
    assert (site["site"], site["status"], site["pages"], site["found"], site["new"], site["indexed"]) == \
        ("colruyt-474", "ok", 1, 1, 0, 1)


def test_second_same_day_run_keeps_one_snapshot_and_no_fake_change(conn, yog):
    src = StubSource([prod("26168", 149)])
    crawl(conn, src, DAY1)
    crawl(conn, src, DAY2)
    src.set_price("26168", 159)
    crawl(conn, src, DAY2)
    second = crawl(conn, src, DAY2 + timedelta(hours=10), trigger="request")
    assert second.changes == 0
    assert [(r[1], r[2]) for r in snapshots(conn)] == [("2026-12-07", 149), ("2026-12-08", 159)]
    assert len(changes(conn)) == 1


def test_price_change_recorded_once_and_survives_purge(conn, yog):
    src = StubSource([prod("26168", 149)])
    crawl(conn, src, DAY1)
    src.set_price("26168", 159)
    report = crawl(conn, src, DAY2)
    assert report.changes == 1
    assert changes(conn) == [("26168", "price", "149", "159", 10, 6.71, "2026-12-08T02:00:05+00:00")]
    assert conn.execute("select new from crawl_run_sites where run_id = ?", (report.run_id,)).fetchone()[0] == 1

    crawl(conn, src, DAY2 + timedelta(days=60), snapshot_days=21)
    assert [r[1] for r in snapshots(conn)] == ["2027-02-06"]
    assert len(changes(conn)) == 1


def test_promo_flip_recorded_with_text_and_end(conn, yog):
    src = StubSource([prod("26168", 149)])
    crawl(conn, src, DAY1)
    src.products["26168"].update(inPromo=True, promotion=[{"publicationEndDate": "2026-12-15", "benefit": [
        {"benefitPercentage": 30}]}])
    report = crawl(conn, src, DAY2)
    assert report.changes == 1
    assert changes(conn) == [("26168", "promo", "off", "on: -30%", None, None, "2026-12-08T02:00:05+00:00")]
    assert tuple(snapshots(conn)[-1])[3:6] == (1, "-30%", "2026-12-15")

    src.products["26168"].update(inPromo=False, promotion=[])
    crawl(conn, src, DAY2 + timedelta(days=1))
    assert changes(conn)[-1][1:4] == ("promo", "on", "off")


def test_no_change_against_missing_price(conn, yog):
    src = StubSource([prod("26168", 149)])
    add_snapshot(conn, "26168", "2026-12-06", None)
    assert crawl(conn, src, DAY1).changes == 0


def test_fetches_mapped_products_and_variants_only(conn, yog):
    add_product(conn, 2, tech="222", status="ignored")
    add_product(conn, 3)                                  # not mapped
    add_product(conn, 4, tech="26168")                    # same technical number: fetched once
    with conn:
        conn.execute("insert into product_variants (product_id, technical_article_no, content) values (?, '26170', '6x1L')",
                     (yog,))
    src = StubSource([prod("26168", 149), prod("26170", 799, content="6x1L")])
    report = crawl(conn, src, DAY1)
    assert src.fetched == [["26168", "26170"]]
    assert (report.products_ok, report.products_failed) == (2, 0)
    rows = {r[0]: r[6] for r in snapshots(conn)}
    assert rows == {"26168": yog, "26170": None}


def test_product_missing_from_response_counts_as_failed(conn, yog):
    add_product(conn, 5, tech="555")
    report = crawl(conn, StubSource([prod("26168", 149)]), DAY1)
    assert (report.products_ok, report.products_failed) == (1, 1)


def test_block_stops_run_stores_backoff_and_skips_next_run(conn, yog):
    src = StubSource([prod("26168", 149)])
    src.error = SourceBlocked(456, None, "blocked")
    report = crawl(conn, src, DAY1)
    assert (report.status, report.blocked) == ("stopped", True)
    run = conn.execute("select * from crawl_runs where id = ?", (report.run_id,)).fetchone()
    assert (run["status"], run["blocked"]) == ("stopped", 1) and run["finished_at"] and "456" in run["error"]
    assert conn.execute("select status from crawl_run_sites").fetchone()[0] == "blocked"
    until = blocked_until(conn, "colruyt-api")
    assert until == DAY1 + timedelta(minutes=60)

    src.error = None
    calls = len(src.fetched)
    skipped = crawl(conn, src, DAY1 + timedelta(minutes=30))
    assert skipped.status == "stopped" and not skipped.blocked
    assert len(src.fetched) == calls
    run = conn.execute("select * from crawl_runs where id = ?", (skipped.run_id,)).fetchone()
    assert run["error"].startswith("backing off until 2026-12-07T03:00:05")
    site = conn.execute("select status from crawl_run_sites where run_id = ?", (skipped.run_id,)).fetchone()
    assert site[0] == "skipped"

    after = crawl(conn, src, DAY1 + timedelta(minutes=61))
    assert after.status == "ok"
    assert blocked_until(conn, "colruyt-api") is None


def test_other_error_marks_run_failed(conn, yog):
    src = StubSource([prod("26168", 149)])
    src.error = RuntimeError("boom")
    report = crawl(conn, src, DAY1)
    assert report.status == "failed"
    run = conn.execute("select * from crawl_runs").fetchone()
    assert run["status"] == "failed" and "boom" in run["error"] and run["finished_at"]
    assert conn.execute("select status, detail from crawl_run_sites").fetchone()[0] == "error"
    assert blocked_until(conn, "colruyt-api") is None


def test_block_during_variant_search_keeps_snapshots(conn):
    add_product(conn, 26168, tech="26168", perishable=0, cadence="weekly")
    src = StubSource([prod("26168", 149)])
    src.search_error = SourceBlocked(429, 600)
    report = crawl(conn, src, DAY1, variant_searches=5)
    assert report.status == "stopped" and report.blocked
    assert len(snapshots(conn)) == 1


# -- variant discovery -------------------------------------------------------------------------

def _variants(conn):
    return [tuple(r) for r in conn.execute(
        "select product_id, technical_article_no, name, content, unit_size, unit from product_variants order by id")]


def test_variant_discovery_keeps_same_brand_and_category_other_size(conn):
    pid = add_product(conn, 26168, tech="26168", perishable=0, cadence="weekly")
    hits = [
        prod("26168", 149),                                         # itself
        prod("26170", 799, content="6x1L", unit_price=133),         # bigger pack: kept
        prod("26180", 129, content="1L", name="yoghurt vol Brik"),  # same size: dropped
        prod("26190", 299, content="2L", brand="BONI"),             # other brand: dropped
        prod("26200", 299, content="2L", category="Snacks"),        # other category: dropped
    ]
    src = StubSource([prod("26168", 149, content="1L")], search={"EVERYDAY yoghurt vol Brik": hits})
    crawl(conn, src, DAY1, variant_searches=5)
    assert src.searched == ["EVERYDAY yoghurt vol Brik"]
    assert _variants(conn) == [(pid, "26170", "EVERYDAY yoghurt vol Brik 6x1L", "6x1L", 6.0, "L")]
    checked = conn.execute("select variants_checked_at from products where id = ?", (pid,)).fetchone()[0]
    assert checked == "2026-12-07T02:00:05+00:00"

    crawl(conn, src, DAY2, variant_searches=5)
    assert src.searched == ["EVERYDAY yoghurt vol Brik"]           # not searched again
    assert "26170" in src.fetched[-1]                              # the variant is now crawled nightly


def test_variant_search_term_drops_size_from_name(conn):
    add_product(conn, 1, tech="1", perishable=0, cadence="monthly")
    src = StubSource([prod("1", 499, brand="DASH", name="wasmiddel 2,5L 50 sc", content="2.5L")])
    crawl(conn, src, DAY1, variant_searches=5)
    assert src.searched == ["DASH wasmiddel"]


def test_variant_discovery_skips_perishables_and_irregulars_and_respects_limit(conn):
    add_product(conn, 1, tech="1", perishable=1, cadence="weekly")
    add_product(conn, 2, tech="2", perishable=None, cadence="weekly")
    add_product(conn, 3, tech="3", perishable=0, cadence="irregular")
    add_product(conn, 4, tech="4", perishable=0, cadence="one-off")
    add_product(conn, 5, tech="5", perishable=0, cadence="weekly", trips=9)
    add_product(conn, 6, tech="6", perishable=0, cadence="biweekly", trips=7)
    add_product(conn, 7, tech="7", perishable=0, cadence="monthly", trips=3)
    add_product(conn, 8, tech="8", perishable=0)                       # no pattern
    src = StubSource([prod(str(n), 100, name=f"thing{n}") for n in range(1, 9)])
    crawl(conn, src, DAY1, variant_searches=2)
    assert src.searched == ["EVERYDAY thing5", "EVERYDAY thing6"]
    crawl(conn, src, DAY2, variant_searches=2)
    assert src.searched[2:] == ["EVERYDAY thing7"]


# -- promo parsing -----------------------------------------------------------------------------

@pytest.mark.parametrize("product, expected", [
    ({}, (None, None)),
    ({"promotion": []}, (None, None)),
    ({"promotion": [{"publicationEndDate": "2026-12-15", "benefit": [{"benefitPercentage": 30}]}]},
     ("-30%", date(2026, 12, 15))),
    ({"promotions": [{"activeEndDate": "2026-12-15T22:59:59.000Z", "description": "2+1 gratis"}]},
     ("2+1 gratis", date(2026, 12, 15))),
    ({"promotion": [{"endDate": "2026-12-20", "longDescription": "Long text", "name": "n"}]},
     ("Long text", date(2026, 12, 20))),
    ({"promotion": [{"name": "Xtra deal", "endDate": "garbage"}]}, ("Xtra deal", None)),
    ({"promotion": [{"benefit": [{"benefitPercentage": "25.0"}]}]}, ("-25%", None)),
    ({"promotion": "not a list"}, (None, None)),
    ({"promotion": [None, "x", {"benefit": "nope"}]}, (None, None)),
    ({"promotion": [{"endDate": "2026-12-20"}, {"endDate": "2026-12-10", "description": "soon"}]},
     ("soon", date(2026, 12, 10))),
])
def test_promo_from_product(product, expected):
    assert promo_from_product(product) == expected


# -- end to end with the real client -----------------------------------------------------------

def test_end_to_end_with_colruyt_api_source(conn):
    pid = add_product(conn, 26168, tech="26168")
    fake = FakeColruyt(products={"products": [PRODUCTS["products"][0]]})
    with make_source(fake) as src:
        report = run_crawl(conn, src, place_id=474, now=DAY1, variant_searches=0)
    assert report.status == "ok" and report.products_ok == 1
    assert snapshots(conn)[0]["price_cents"] == 149 and snapshots(conn)[0]["product_id"] == pid
    assert [r.url.params["technicalArtNos"] for r in fake.api_requests] == ["26168"]


def test_end_to_end_block_from_http_456(conn):
    add_product(conn, 26168, tech="26168")
    fake = FakeColruyt()
    fake.override["/api/products"] = httpx.Response(456, text="no")
    with make_source(fake) as src:
        report = run_crawl(conn, src, place_id=474, now=DAY1)
    assert (report.status, report.blocked) == ("stopped", True)
    assert blocked_until(conn, "colruyt-api") is not None


DAY = datetime(2026, 12, 9, 2, 0, tzinfo=timezone.utc)


def test_low_confidence_auto_mappings_are_not_crawled(conn):
    add_product(conn, 1, tech="111")
    add_product(conn, 2, tech="222")
    with conn:
        conn.execute("update products set mapping_confidence = 0.3 where article_no = 2")
    src = StubSource([prod("111", 100), prod("222", 200)])
    crawl(conn, src, DAY)
    assert src.fetched == [["111"]]


def test_missing_products_are_listed_on_the_site_row(conn):
    add_product(conn, 1, tech="111")
    add_product(conn, 2, tech="222")
    crawl(conn, StubSource([prod("111", 100)]), DAY)
    detail = conn.execute("select detail from crawl_run_sites").fetchone()[0]
    assert "1 of 2 products not returned" in detail and "222" in detail


def test_crawl_block_backoff_starts_at_the_block(conn):
    add_product(conn, 1, tech="111")
    src = StubSource([prod("111", 100)])
    src.error = SourceBlocked(456)
    later = DAY + timedelta(minutes=4)
    crawl(conn, src, DAY, clock=lambda: later)
    assert blocked_until(conn, "colruyt-api") == later + timedelta(hours=1)
