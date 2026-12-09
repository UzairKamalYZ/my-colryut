"""Colruyt website API client (spec §4): article lookup via search, prices via the batch endpoint.

Politeness: one call at a time with a random 5–8 s pause between calls, a realistic
browser User-Agent with Origin/Referer, and no evasion. A refusal (403/405/429/456) or a
non-JSON body (bot page) raises SourceBlocked so the caller can stop and back off.
"""
from __future__ import annotations

import logging
import random
import re
import time
from decimal import Decimal
from typing import Any, Callable, Sequence
from urllib.parse import quote, quote_plus

import httpx

from colruyt_intel.pricing.source import CatalogHit, PriceQuote, SourceBlocked

log = logging.getLogger(__name__)

MODEL_URL = "https://www.colruyt.be/content/clp/nl.model.json"
API_BASE = "https://apip.colruyt.be/gateway/emec.colruyt.protected.bffsvc/cg/{lang}/api"
SITE = "https://www.colruyt.be"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BLOCK_STATUSES = frozenset({403, 405, 429, 456})
BATCH_SIZE = 25  # the products endpoint returns at most 25 per call
DELAY_SECONDS = (5.0, 8.0)
SEARCH_SIZE = 5

_KEY_RE = re.compile(r"X-CG-APIKey:\s*([A-Za-z0-9-]+)")


class ColruytApiError(Exception):
    """A failure that is not a block (bad key after a refresh, 5xx, unexpected status)."""


class ColruytApiSource:
    name = "colruyt-api"

    def __init__(
        self,
        place_id: int,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        lang: str = "nl",
    ) -> None:
        self.place_id = place_id
        self._api_base = API_BASE.format(lang=lang)
        self._owns_client = client is None
        self._client = client if client is not None else httpx.Client(timeout=30.0)
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._api_key: str | None = None
        self._calls = 0

    # -- PriceSource -------------------------------------------------------------------

    def lookup_article(self, article_no: int) -> list[CatalogHit]:
        return [hit_from_product(p) for p in self.search_products(str(article_no))]

    def fetch_prices(self, technical_article_nos: Sequence[str]) -> list[PriceQuote]:
        return [quote_from_product(p) for p in self.fetch_products(technical_article_nos)]

    # -- raw endpoints ------------------------------------------------------------------

    def search_products(self, term: str) -> list[dict[str, Any]]:
        """Raw product dicts from the search endpoint (one call)."""
        url = (
            f"{self._api_base}/product-search-prs?searchTerm={quote_plus(term)}&placeId={self.place_id}"
            f"&size={SEARCH_SIZE}&sort=relevancy+desc&skip=0"
        )
        return list(self._api_get(url).get("products") or [])

    def fetch_products(self, technical_article_nos: Sequence[str]) -> list[dict[str, Any]]:
        """Raw product dicts from the batch endpoint, one call per 50 numbers."""
        products: list[dict[str, Any]] = []
        nos = [str(n) for n in technical_article_nos]
        for start in range(0, len(nos), BATCH_SIZE):
            csv = ",".join(quote(n, safe="") for n in nos[start:start + BATCH_SIZE])
            url = f"{self._api_base}/products?placeId={self.place_id}&dataGroup=ALL&technicalArtNos={csv}"
            products.extend(self._api_get(url).get("products") or [])
        return products

    # -- lifecycle ----------------------------------------------------------------------

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> ColruytApiSource:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- internals ----------------------------------------------------------------------

    def _api_get(self, url: str) -> dict[str, Any]:
        if self._api_key is None:
            self._api_key = self._read_api_key()
        resp = self._send(url, api_key=self._api_key)
        if resp.status_code == 401:
            log.info("Colruyt API key rejected; re-reading it once")
            self._api_key = self._read_api_key()
            resp = self._send(url, api_key=self._api_key)
            if resp.status_code == 401:
                raise ColruytApiError("HTTP 401 again after re-reading the API key")
        return _json_or_block(resp)

    def _read_api_key(self) -> str:
        resp = self._send(MODEL_URL, api_key=None)
        _json_or_block(resp)
        match = _KEY_RE.search(resp.text)
        if not match:
            raise ColruytApiError("no X-CG-APIKey found in nl.model.json")
        return match.group(1)

    def _send(self, url: str, *, api_key: str | None) -> httpx.Response:
        if self._calls:
            self._sleep(self._rng.uniform(*DELAY_SECONDS))
        self._calls += 1
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Origin": SITE,
            "Referer": f"{SITE}/",
        }
        if api_key is not None:
            headers["X-CG-APIKey"] = api_key
        try:
            return self._client.get(url, headers=headers)
        except httpx.HTTPError as exc:
            raise ColruytApiError(f"request failed: {exc}") from exc


def _json_or_block(resp: httpx.Response) -> dict[str, Any]:
    if resp.status_code in BLOCK_STATUSES:
        raise SourceBlocked(resp.status_code, _retry_after(resp), resp.reason_phrase)
    if resp.status_code != 200:
        raise ColruytApiError(f"HTTP {resp.status_code} from {resp.url.path}")
    try:
        data = resp.json()
    except ValueError:
        raise SourceBlocked(resp.status_code, _retry_after(resp), "non-JSON body (bot page?)") from None
    if not isinstance(data, dict):
        raise SourceBlocked(resp.status_code, None, "unexpected JSON shape")
    return data


def _retry_after(resp: httpx.Response) -> int | None:
    value = resp.headers.get("Retry-After", "").strip()
    return int(value) if value.isdigit() else None


def _cents(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return int((Decimal(str(value)) * 100).quantize(Decimal(1)))


def quote_from_product(product: dict[str, Any]) -> PriceQuote:
    price = product.get("price") or {}
    has_price = product.get("isPriceAvailable", True) and bool(price)
    return PriceQuote(
        technical_article_no=str(product["technicalArticleNumber"]),
        price_cents=_cents(price.get("basicPrice")) if has_price else None,
        unit_price_cents=_cents(price.get("measurementUnitPrice")) if has_price else None,
        unit=price.get("measurementUnit") if has_price else None,
        promo_active=bool(product.get("inPromo")) or price.get("isPromoActive") == "Y",
        promo_text=None,  # promotion details come from the promotion endpoint (Phase 4)
        promo_end=None,
        available=bool(product.get("isAvailable", True)),
    )


def hit_from_product(product: dict[str, Any]) -> CatalogHit:
    commercial = product.get("commercialArticleNumber")
    return CatalogHit(
        technical_article_no=str(product["technicalArticleNumber"]),
        commercial_article_no=str(commercial) if commercial is not None else None,
        name=product.get("LongName") or product.get("name") or "",
        content=product.get("content"),
        measurement_unit=(product.get("price") or {}).get("measurementUnit"),
        is_weighed=bool(product.get("IsWeightArticle")),
    )
