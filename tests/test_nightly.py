from datetime import datetime, timedelta, timezone

from colruyt_intel.nightly import backfill_product_info, backup_db, nightly_job
from colruyt_intel.pricing.backoff import record_block
from colruyt_intel.pricing.source import SourceBlocked
from tests.seed import add_product

NOW = datetime(2026, 12, 9, 2, 0, tzinfo=timezone.utc)


def raw(tech, commercial=None, frozen=False, price=1.49):
    return {"technicalArticleNumber": tech, "commercialArticleNumber": commercial or tech,
            "LongName": f"P{tech}", "content": "1L", "topCategoryName": "Crémerie",
            "IsFoodArticle": True, "IsFrozenArticle": frozen, "thumbNail": f"https://img/{tech}.jpg",
            "isAvailable": True, "isPriceAvailable": True, "inPromo": False,
            "price": {"basicPrice": price, "measurementUnitPrice": price, "measurementUnit": "L"}}


class Source:
    name = "colruyt-api"

    def __init__(self, products, block_search=False):
        self.products = {p["technicalArticleNumber"]: p for p in products}
        self.block_search = block_search
        self.fetch_calls = []
        self.search_calls = []

    def fetch_products(self, nos):
        self.fetch_calls.append(list(nos))
        return [p for n, p in self.products.items() if n in nos or p["commercialArticleNumber"] in nos]

    def search_products(self, term):
        self.search_calls.append(term)
        if self.block_search:
            raise SourceBlocked(456)
        return [p for p in self.products.values() if p["commercialArticleNumber"] == term]

    def close(self):
        pass


def test_backfill_sets_frozen_image_and_category_for_mapped_products(conn):
    add_product(conn, 111, tech="111")
    with conn:
        conn.execute("update products set is_frozen = null, image_url = null")
    n = backfill_product_info(conn, Source([raw("111", frozen=True)]))
    row = conn.execute("select is_frozen, image_url, category from products").fetchone()
    assert n == 1
    assert (row["is_frozen"], row["image_url"], row["category"]) == (1, "https://img/111.jpg", "Crémerie")


def test_backfill_skips_products_that_already_have_info(conn):
    add_product(conn, 111, tech="111")
    with conn:
        conn.execute("update products set is_frozen = 0")
    src = Source([raw("111")])
    assert backfill_product_info(conn, src) == 0
    assert src.fetch_calls == []


def test_nightly_crawls_first_then_maps_pending_products(conn, tmp_path):
    add_product(conn, 222, "pending one")          # not mapped yet
    add_product(conn, 111, tech="111")
    src = Source([raw("111"), raw("222")])
    report = nightly_job(conn, src, place_id=474, now=NOW, trigger="schedule", map_limit=5,
                         backup_dir=tmp_path / "backups")
    assert report.status == "ok"
    assert src.fetch_calls[0] == ["111"]           # prices first: only what was mapped before tonight
    assert conn.execute("select technical_article_no from products where article_no = 222").fetchone()[0] == "222"
    snaps = {r[0] for r in conn.execute("select technical_article_no from price_snapshots")}
    assert snaps == {"111"}                        # the newly mapped one gets its price tomorrow


def test_nightly_writes_a_dated_backup(conn, tmp_path):
    add_product(conn, 111, tech="111")
    nightly_job(conn, Source([raw("111")]), place_id=474, now=NOW, trigger="schedule",
                backup_dir=tmp_path / "backups")
    assert [p.name for p in (tmp_path / "backups").iterdir()] == ["colruyt-2026-12-09.db"]


def test_a_block_during_mapping_keeps_tonights_prices(conn, tmp_path):
    add_product(conn, 111, tech="111")
    add_product(conn, 222, "pending one")
    src = Source([raw("111")], block_search=True)  # 222 is not in the batch, so mapping searches and is blocked
    report = nightly_job(conn, src, place_id=474, now=NOW, trigger="schedule", backup_dir=tmp_path / "b")
    assert report.status == "ok"
    assert conn.execute("select count(*) from price_snapshots").fetchone()[0] == 1
    assert conn.execute("select blocked_until from source_backoff").fetchone()[0] is not None


def test_backoff_from_an_earlier_night_skips_everything(conn, tmp_path):
    add_product(conn, 111, tech="111")
    record_block(conn, "colruyt-api", 456, None, NOW - timedelta(minutes=10))
    src = Source([raw("111")])
    report = nightly_job(conn, src, place_id=474, now=NOW, trigger="schedule",
                         backup_dir=tmp_path / "b")
    assert report.status == "stopped"
    assert src.fetch_calls == [] and src.search_calls == []


def test_backup_keeps_the_newest_14(conn, tmp_path):
    d = tmp_path / "backups"
    d.mkdir()
    for day in range(1, 21):
        (d / f"colruyt-2026-11-{day:02d}.db").write_text("x")
    backup_db(conn, d, today="2026-12-09", keep=14)
    names = sorted(p.name for p in d.iterdir())
    assert len(names) == 14
    assert names[-1] == "colruyt-2026-12-09.db" and names[0] == "colruyt-2026-11-08.db"


def test_nightly_repairs_perishable_flags(conn, tmp_path):
    add_product(conn, 111, tech="111")
    with conn:
        conn.execute("update products set category = 'Crémerie', is_perishable = 0, is_frozen = 0")
    nightly_job(conn, Source([raw("111")]), place_id=474, now=NOW, trigger="schedule", backup_dir=tmp_path / "b")
    assert conn.execute("select is_perishable from products").fetchone()[0] == 1
