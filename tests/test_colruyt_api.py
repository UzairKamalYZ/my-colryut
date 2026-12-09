import json
import random

import httpx
import pytest

from colruyt_intel.pricing.colruyt_api import (
    ColruytApiError,
    ColruytApiSource,
    quote_from_product,
)
from colruyt_intel.pricing.source import CatalogHit, PriceQuote, SourceBlocked
from tests.conftest import FIXTURES

MODEL = (FIXTURES / "colruyt_model.json").read_text()
PRODUCTS = json.loads((FIXTURES / "colruyt_products.json").read_text())
SEARCH = json.loads((FIXTURES / "colruyt_search.json").read_text())


class FakeColruyt:
    """MockTransport handler: serves model.json and the product APIs, records every request."""

    def __init__(self, keys=("test-key-123",), products=PRODUCTS, search=SEARCH):
        self.keys = list(keys)  # successive model.json reads return these keys
        self.model_reads = 0
        self.requests: list[httpx.Request] = []
        self.products = products
        self.search = search
        self.override: dict[str, httpx.Response] = {}  # path suffix -> forced response
        self.valid_key = self.keys[-1]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path.endswith("nl.model.json"):
            key = self.keys[min(self.model_reads, len(self.keys) - 1)]
            self.model_reads += 1
            return httpx.Response(200, text=MODEL.replace("test-key-123", key),
                                  headers={"content-type": "application/json"})
        for suffix, resp in self.override.items():
            if path.endswith(suffix):
                return resp
        if request.headers.get("x-cg-apikey") != self.valid_key:
            return httpx.Response(401, json={"error": "unauthorized"})
        if path.endswith("/api/products"):
            return httpx.Response(200, json=self.products)
        if path.endswith("/api/product-search-prs"):
            return httpx.Response(200, json=self.search)
        return httpx.Response(404)

    @property
    def api_requests(self):
        return [r for r in self.requests if r.url.host == "apip.colruyt.be"]


def make_source(fake, delays=None):
    delays = delays if delays is not None else []
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return ColruytApiSource(474, client=client, sleep=delays.append, rng=random.Random(1))


def test_api_key_read_from_model_json_and_sent():
    fake = FakeColruyt()
    with make_source(fake) as src:
        src.fetch_products(["26168"])
        src.lookup_article(26168)
    assert fake.model_reads == 1
    assert [r.headers["x-cg-apikey"] for r in fake.api_requests] == ["test-key-123"] * 2
    req = fake.api_requests[0]
    assert req.headers["origin"] == "https://www.colruyt.be"
    assert req.headers["referer"].startswith("https://www.colruyt.be")
    assert "Mozilla/5.0" in req.headers["user-agent"]
    assert "x-cg-language" not in req.headers
    assert req.url.params["placeId"] == "474"
    assert req.url.params["dataGroup"] == "ALL"
    assert req.url.params["technicalArtNos"] == "26168"
    assert "isAvailable" not in req.url.params


def test_lookup_article_uses_search_and_returns_hits():
    fake = FakeColruyt()
    with make_source(fake) as src:
        hits = src.lookup_article(26168)
    req = fake.api_requests[0]
    assert req.url.path.endswith("/product-search-prs")
    assert (req.url.params["searchTerm"], req.url.params["placeId"], req.url.params["size"]) == ("26168", "474", "5")
    assert req.url.params["sort"] == "relevancy desc"
    assert hits == [CatalogHit("26168", "26168", "EVERYDAY yoghurt vol Brik 1L", "1L", "L", False)]


def test_401_rereads_key_once_then_succeeds():
    fake = FakeColruyt(keys=["old-key", "new-key"])
    with make_source(fake) as src:
        products = src.fetch_products(["26168"])
    assert len(products) == 3
    assert fake.model_reads == 2
    assert [r.headers["x-cg-apikey"] for r in fake.api_requests] == ["old-key", "new-key"]


def test_second_401_raises():
    fake = FakeColruyt(keys=["old-key", "still-old"])
    fake.valid_key = "never"
    with make_source(fake) as src, pytest.raises(ColruytApiError, match="401"):
        src.fetch_products(["26168"])
    assert fake.model_reads == 2
    assert len(fake.api_requests) == 2


@pytest.mark.parametrize("status", [403, 405, 429, 456])
def test_456_raises_source_blocked(status):
    fake = FakeColruyt()
    fake.override["/api/products"] = httpx.Response(status, text="no", headers={"Retry-After": "120"})
    with make_source(fake) as src, pytest.raises(SourceBlocked) as exc:
        src.fetch_products(["26168"])
    assert (exc.value.status, exc.value.retry_after) == (status, 120)


def test_html_body_raises_source_blocked():
    fake = FakeColruyt()
    fake.override["/api/products"] = httpx.Response(
        200, text="<html><body>Request unsuccessful. Incapsula incident</body></html>",
        headers={"content-type": "text/html"})
    with make_source(fake) as src, pytest.raises(SourceBlocked) as exc:
        src.fetch_products(["26168"])
    assert exc.value.status == 200


def test_server_error_is_api_error_not_block():
    fake = FakeColruyt()
    fake.override["/api/products"] = httpx.Response(503, json={})
    with make_source(fake) as src, pytest.raises(ColruytApiError):
        src.fetch_products(["26168"])


def test_delay_between_calls_is_5_to_8_seconds():
    fake = FakeColruyt()
    delays: list[float] = []
    with make_source(fake, delays) as src:
        for _ in range(4):
            src.lookup_article(26168)
    # model.json + 4 searches = 5 calls -> 4 pauses, none before the first call
    assert len(fake.requests) == 5
    assert len(delays) == 4
    assert all(5.0 <= d <= 8.0 for d in delays)
    assert len(set(delays)) > 1  # random, not a fixed pause


def test_batch_is_chunked_by_25():
    """The real endpoint returns at most 25 products per call (seen 2026-12-09: 3 calls of 50 gave 75)."""
    fake = FakeColruyt(products={"products": []})
    nos = [str(n) for n in range(1000, 1060)]
    with make_source(fake) as src:
        assert src.fetch_products(nos) == []
    sent = [r.url.params["technicalArtNos"].split(",") for r in fake.api_requests]
    assert [len(s) for s in sent] == [25, 25, 10]
    assert sum(sent, []) == nos


def test_batch_gets_every_product_when_the_api_caps_pages_at_25():
    def capped(request):
        nos = request.url.params.get("technicalArtNos", "").split(",")
        return httpx.Response(200, json={"products": [
            {"technicalArticleNumber": n, "commercialArticleNumber": n} for n in nos][:25]})

    class Fake(FakeColruyt):
        def __call__(self, request):
            if request.url.path.endswith("/api/products") and request.headers.get("x-cg-apikey") == self.valid_key:
                self.requests.append(request)
                return capped(request)
            return super().__call__(request)

    nos = [str(n) for n in range(1000, 1060)]
    with make_source(Fake()) as src:
        assert len(src.fetch_products(nos)) == 60


def test_quote_from_product_reads_price_unit_and_promo():
    yog, frozen, banana = PRODUCTS["products"]
    assert quote_from_product(yog) == PriceQuote("26168", 149, 149, "L", False, None, None, True)
    assert quote_from_product(frozen) == PriceQuote("500123", 399, 399, "KG", True, None, None, True)
    assert quote_from_product(banana).available is False


def test_quote_without_price_has_no_cents():
    product = dict(PRODUCTS["products"][0], isPriceAvailable=False, price={})
    q = quote_from_product(product)
    assert (q.price_cents, q.unit_price_cents, q.unit) == (None, None, None)


def test_fetch_prices_builds_quotes():
    fake = FakeColruyt()
    with make_source(fake) as src:
        quotes = src.fetch_prices(["26168", "500123", "4100"])
    assert [q.technical_article_no for q in quotes] == ["26168", "500123", "4100"]
    assert src.name == "colruyt-api"


def test_language_is_used_in_api_path():
    fake = FakeColruyt()
    client = httpx.Client(transport=httpx.MockTransport(fake))
    with ColruytApiSource(474, client=client, sleep=lambda s: None, lang="fr") as source:
        source.search_products("26168")
    assert "/cg/fr/api/product-search-prs" in fake.api_requests[0].url.path


def test_default_language_is_dutch_path():
    fake = FakeColruyt()
    with make_source(fake) as source:
        source.search_products("26168")
    assert "/cg/nl/api/" in fake.api_requests[0].url.path
