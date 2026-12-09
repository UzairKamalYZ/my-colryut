from datetime import date

import pytest
from fastapi.testclient import TestClient

from colruyt_intel.api.app import create_app
from colruyt_intel.db.schema import connect, init_db
from colruyt_intel.ingest.importer import import_file
from colruyt_intel.learning import learn
from colruyt_intel.settings import Settings
from tests.conftest import fixture_pages

H = {"X-Requested-With": "colruyt-intel"}
TODAY = date(2026, 6, 16)  # Tuesday after the Friday 12/06 receipt
BY_CONTENT = {b"%PDF-big": "receipt_big_2pages.txt", b"%PDF-topup": "receipt_topup_vouchers.txt"}


def extractor(path):
    return fixture_pages(BY_CONTENT[path.read_bytes()])


def ocr_reader(path, ctx):
    """Photos in these tests 'contain' the top-up receipt."""
    from colruyt_intel.ingest.receipt_parser import parse_receipt
    return parse_receipt(fixture_pages("receipt_topup_vouchers.txt"))


class StubCatalog:
    name = "colruyt-api"

    def search_products(self, term):
        return [{"technicalArticleNumber": "999", "commercialArticleNumber": term,
                 "LongName": "EVERYDAY Lait entier brique 1L", "content": "1L",
                 "price": {"basicPrice": 0.89}}]

    def close(self):
        pass


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("COLRUYT_DATA_DIR", str(tmp_path / "data"))
    return Settings.from_env(load_env_file=False)


@pytest.fixture
def client(settings, tmp_path):
    conn = connect(settings.db_file)
    init_db(conn)
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-big")
    import_file(conn, pdf, settings.receipts_dir, extractor=extractor)
    learn(conn, None)
    conn.close()
    app = create_app(settings, source_factory=lambda s: StubCatalog(), extractor=extractor,
                     ocr_reader=ocr_reader, web_dist=tmp_path / "dist", today=lambda: TODAY)
    return TestClient(app)


def test_healthz(client):
    assert client.get("/healthz").json() == {"ok": True}


def test_post_without_header_is_forbidden(client):
    r = client.post("/api/mappings/1", json={"action": "ignore"})
    assert r.status_code == 403


def test_receipts_list_and_detail(client):
    rows = client.get("/api/receipts").json()
    assert len(rows) == 1
    assert {k: rows[0][k] for k in ("store_name", "paid_cents", "lines", "status")} == {
        "store_name": "CADI WOLUWE-ST-P", "paid_cents": 5389, "lines": 9, "status": "ok"}
    detail = client.get(f"/api/receipts/{rows[0]['id']}").json()
    milk = next(l for l in detail["lines"] if l["article_no"] == 17691)
    assert (milk["qty"], milk["unit_price_cents"], milk["amount_cents"]) == (12, 89, 1064)


def test_receipt_not_found(client):
    assert client.get("/api/receipts/999").status_code == 404


def test_upload_reports_each_file_and_imports_the_good_ones(client):
    files = [
        ("files", ("notes.txt", b"hello", "text/plain")),
        ("files", ("again.pdf", b"%PDF-big", "application/pdf")),
        ("files", ("topup.pdf", b"%PDF-topup", "application/pdf")),
    ]
    r = client.post("/api/receipts", files=files, headers=H)
    assert r.status_code == 200
    statuses = {x["filename"]: x["status"] for x in r.json()}
    assert statuses == {"notes.txt": "failed", "again.pdf": "duplicate", "topup.pdf": "imported"}
    assert len(client.get("/api/receipts").json()) == 2
    # learning ran for the new receipt: its articles now have products and patterns
    assert any(p["article_no"] == 13028 for p in client.get("/api/products").json())


def test_upload_accepts_photos_of_paper_receipts(client):
    files = [("files", ("IMG_1234.jpg", b"\xff\xd8\xff\xe0 photo", "image/jpeg")),
             ("files", ("scan.gif", b"GIF89a", "image/gif"))]
    r = client.post("/api/receipts", files=files, headers=H)
    by_name = {x["filename"]: x for x in r.json()}
    assert by_name["IMG_1234.jpg"]["status"] == "imported"
    assert by_name["scan.gif"]["status"] == "failed"
    assert "photo" in by_name["scan.gif"]["reason"]


def test_mapping_review_lists_unmatched(client, settings):
    conn = connect(settings.db_file)
    with conn:
        conn.execute("update products set mapping_status = 'unmatched' where article_no = 17691")
    conn.close()
    items = client.get("/api/mappings/review").json()
    assert [(i["article_no"], i["status"]) for i in items] == [(17691, "unmatched")]


def test_mapping_candidates_and_set(client):
    pid = next(p["id"] for p in client.get("/api/products").json() if p["article_no"] == 17691)
    cands = client.get(f"/api/mappings/{pid}/candidates").json()
    assert cands == [{"technical_article_no": "999", "name": "EVERYDAY Lait entier brique 1L",
                      "content": "1L", "price_cents": 89}]
    r = client.post(f"/api/mappings/{pid}", json={"action": "set", "technical_article_no": "999"}, headers=H)
    assert r.json() == {"ok": True}
    product = client.get(f"/api/products/{pid}").json()["product"]
    assert (product["technical_article_no"], product["mapping_status"]) == ("999", "confirmed")


def test_mapping_ignore_and_bad_action(client):
    pid = client.get("/api/products").json()[0]["id"]
    assert client.post(f"/api/mappings/{pid}", json={"action": "ignore"}, headers=H).json() == {"ok": True}
    assert client.post(f"/api/mappings/{pid}", json={"action": "nope"}, headers=H).status_code == 422


def test_spa_fallback_serves_index(settings, tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>app</html>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    c = TestClient(create_app(settings, web_dist=dist))
    r = c.get("/products/12")
    assert r.status_code == 200 and "app" in r.text
    assert r.headers["cache-control"] == "no-cache"
    assert c.get("/assets/app.js").text == "console.log(1)"
    assert c.get("/api/nope").status_code == 404


def _make_milk_weekly(settings):
    conn = connect(settings.db_file)
    with conn:
        conn.execute(
            """update product_patterns set cadence = 'weekly', median_interval_days = 7, iqr_days = 0,
               typical_qty = 12, units_per_day = 1.7, last_bought = '2026-06-12', runs_out_on = '2026-06-19', trips = 4
               where product_id = (select id from products where article_no = 17691)""")
    conn.close()


def test_basket_uses_receipt_prices_when_no_crawl(client, settings):
    _make_milk_weekly(settings)
    b = client.get("/api/basket").json()
    assert b["next_trip"]["date"] == "2026-06-19"
    milk = next(i for i in b["items"] if i["name"] == "EVERYDAY Lait entier brique 1L")
    assert (milk["qty"], milk["unit_price_cents"], milk["cost_cents"], milk["price_source"]) == (12, 89, 1068, "receipt")
    assert b["total_cents"] == sum(i["cost_cents"] or 0 for i in b["items"])


def test_summary_shape(client, settings):
    _make_milk_weekly(settings)
    s = client.get("/api/summary").json()
    assert s["next_trip"]["date"] == "2026-06-19"
    assert s["next_trip"]["item_count"] >= 1 and s["next_trip"]["total_cents"] >= 1068
    assert (s["this_week_cents"], s["last_week_cents"]) == (0, 5389)
    assert s["diff_cents"] == s["next_trip"]["total_cents"] - 5389
    assert set(s["advice_counts"]) == {"buy_now", "delay", "bulk"}
    assert s["last_crawl"] is None and s["prices_from"] == "receipt"


def test_advice_is_a_list(client):
    assert client.get("/api/advice").json() == []


def test_products_list_has_receipt_prices(client):
    milk = next(p for p in client.get("/api/products").json() if p["article_no"] == 17691)
    assert (milk["price_cents"], milk["unit"]) == (89, "pc")


class StubCrawler:
    def __init__(self, ok=True):
        self.ok = ok

    def request_run_now(self):
        return self.ok

    def status(self):
        return {"running": False, "next_run_at": "2026-06-17T02:00:00+00:00", "run_now_pending": False,
                "last_started_at": None}


def _client_with(settings, tmp_path, crawler):
    return TestClient(create_app(settings, crawler=crawler, web_dist=tmp_path / "dist", today=lambda: TODAY))


def test_crawler_status(settings, tmp_path):
    c = _client_with(settings, tmp_path, StubCrawler())
    body = c.get("/api/crawler").json()
    assert body["runs"] == [] and body["backoff"] is None
    assert body["next_run_at"] == "2026-06-17T02:00:00+00:00" and body["run_now_pending"] is False


def test_crawler_run_now_and_cooldown(settings, tmp_path):
    assert _client_with(settings, tmp_path, StubCrawler(True)).post("/api/crawler/run", headers=H).json() == {"ok": True}
    r = _client_with(settings, tmp_path, StubCrawler(False)).post("/api/crawler/run", headers=H)
    assert r.status_code == 429


def test_crawler_run_without_service(settings, tmp_path):
    r = _client_with(settings, tmp_path, None).post("/api/crawler/run", headers=H)
    assert r.status_code == 503


def test_product_detail_carries_current_price_like_the_list(client):
    pid = next(p["id"] for p in client.get("/api/products").json() if p["article_no"] == 17691)
    product = client.get(f"/api/products/{pid}").json()["product"]
    assert (product["price_cents"], product["unit"], product["promo_active"]) == (89, "pc", False)
    apples = next(p["id"] for p in client.get("/api/products").json() if p["article_no"] == 8099)
    assert client.get(f"/api/products/{apples}").json()["product"]["unit"] == "kg"


class BlockingCatalog(StubCatalog):
    calls = 0

    def search_products(self, term):
        BlockingCatalog.calls += 1
        from colruyt_intel.pricing.source import SourceBlocked
        raise SourceBlocked(456)


def test_candidates_respect_and_record_the_backoff(settings, tmp_path, client):
    from colruyt_intel.pricing.backoff import blocked_until
    pid = client.get("/api/products").json()[0]["id"]
    c = TestClient(create_app(settings, source_factory=lambda s: BlockingCatalog(), web_dist=tmp_path / "dist",
                              today=lambda: TODAY))
    assert c.get(f"/api/mappings/{pid}/candidates").status_code == 503
    conn = connect(settings.db_file)
    assert blocked_until(conn, "colruyt-api") is not None      # the block is recorded
    conn.close()
    assert c.get(f"/api/mappings/{pid}/candidates").status_code == 503
    assert BlockingCatalog.calls == 1                            # second request made no call


def test_review_shows_the_suggested_catalog_name(client, settings):
    conn = connect(settings.db_file)
    with conn:
        conn.execute("""update products set technical_article_no = '555', mapping_confidence = 0.4,
                        catalog_name = 'EVERYDAY Lait demi-écrémé 1L' where article_no = 17691""")
    conn.close()
    item = next(i for i in client.get("/api/mappings/review").json() if i["article_no"] == 17691)
    assert (item["status"], item["catalog_name"]) == ("review", "EVERYDAY Lait demi-écrémé 1L")


def test_upload_handler_is_not_async():
    # parsing PDFs and relearning are blocking work; an async handler would freeze the event loop
    import inspect
    from colruyt_intel.api import routes_receipts
    assert not inspect.iscoroutinefunction(routes_receipts.upload_receipts)
