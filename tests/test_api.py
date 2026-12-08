from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from colruyt_intel.api.app import create_app
from colruyt_intel.db.schema import connect, init_db
from colruyt_intel.ingest.importer import import_file
from colruyt_intel.learning import learn
from colruyt_intel.settings import Settings
from tests.conftest import fixture_pages

H = {"X-Requested-With": "colruyt-intel"}
BY_CONTENT = {b"%PDF-big": "receipt_big_2pages.txt", b"%PDF-topup": "receipt_topup_vouchers.txt"}


def extractor(path):
    return fixture_pages(BY_CONTENT[path.read_bytes()])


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
                     web_dist=tmp_path / "dist")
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
