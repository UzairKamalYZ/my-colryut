# Phase 3 (Product mapping + pattern model) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the imported receipt lines into a product master mapped to Colruyt's catalog, and compute an explainable shopping-pattern model (cadence, consumption, run-out dates, trip types). Show the cadence table for your review.

**Architecture:** Two independent tracks, built in parallel by subagents in separate worktrees. **Track A** (`pricing/colruyt_api.py`, `pricing/backoff.py`, `catalog/`) is the Colruyt API client for lookups plus the mapping job. **Track B** (`patterns/`) is pure functions over receipt lines, plus a recompute job that writes `product_patterns` and `trips`. The orchestrator merges both, wires the import → recompute hook and the CLI, and runs everything on the real DB.

**Tech Stack:** Python 3.13, uv, httpx (new dependency), stdlib sqlite3/statistics, pytest (+ `httpx.MockTransport` for API tests).

**Spec:** `docs/superpowers/specs/2026-12-08-colruyt-intel-design.md` (§2.3–2.5 of the brief; spec §4, §6, §7)

## Global Constraints

- Everything in Phase 2's Global Constraints still holds: uv, `COLRUYT_` settings, stdlib sqlite3, cents/milli integers, no network in tests, no real receipts in git.
- Politeness (spec §4, decision 3 "back off only"):
  - Random delay 5–8 s between calls, one call at a time.
  - Realistic User-Agent, `Origin`/`Referer: https://www.colruyt.be`.
  - Headers `X-CG-APIKey` (read from `https://www.colruyt.be/content/clp/nl.model.json`, re-read once on 401) and `X-CG-Language` absent unless needed.
  - On 403/405/429/456 or a non-JSON body → raise `SourceBlocked`, persist backoff in `source_backoff` (60 min, doubling, cap 24 h, honour `Retry-After`) and stop the job.
  - No headless browser, no proxies.
- Endpoints (verified 2026-12-08):
  - batch: `GET https://apip.colruyt.be/gateway/emec.colruyt.protected.bffsvc/cg/nl/api/products?placeId={place}&dataGroup=ALL&technicalArtNos={csv}` (no `isAvailable` filter)
  - search: `GET https://apip.colruyt.be/gateway/emec.colruyt.protected.bffsvc/cg/nl/api/product-search-prs?searchTerm={q}&placeId={place}&size=5&sort=relevancy+desc&skip=0`
- `products.mapping_status='confirmed'` rows are never overwritten by automatic mapping.
- Article numbers: receipts/DB use `int` (`receipt_lines.article_no`, `products.article_no`); everything from the API (`CatalogHit.*_article_no`, `technical_article_no` columns) stays `str` as Colruyt returns it. Compare with `str(article_no)`.
- The pattern model version is `"1"`. Every pattern row has `explanation` JSON a person can read.

## Review Focus

1. Colruyt blocks mid-mapping: the mapped products are kept, the job stops, and the next run resumes with the unmapped ones and doesn't start before the backoff expires. → Task A2 test.
2. The API key rotates (401): re-read once, then retry. A second 401 is reported as failure, not as a loop. → Task A1 test.
3. A holiday gap (56 days between 23/06 and 18/08) must not turn weekly staples into "monthly" or "irregular". → Task B1 test.
4. A product bought only once has cadence `one-off`, no consumption rate and no run-out date, and doesn't crash. → Task B1 test.
5. A weighed product (bananas in kg) gets a consumption rate in kg/day and a typical qty in kg, never a count of bags. → Task B1 test.

---

## Track A (subagent, worktree `phase3-mapping`)

### Task A1: Colruyt API client (lookup + batch) + persisted backoff

**Files:** Create `colruyt_intel/pricing/colruyt_api.py`, `colruyt_intel/pricing/backoff.py`; tests `tests/test_colruyt_api.py`, `tests/test_backoff.py`, sanitised response fixtures `tests/fixtures/colruyt_products.json`, `tests/fixtures/colruyt_search.json`.

**Interfaces:**
- Consumes: `CatalogHit`, `PriceQuote`, `SourceBlocked`, `PriceSource` (pricing/source.py); `source_backoff` table.
- Produces:
  - `ColruytApiSource(place_id: int, *, client: httpx.Client | None = None, sleep: Callable[[float], None] = time.sleep, rng: random.Random | None = None)` implementing `PriceSource`, `name = "colruyt-api"`, with `close()` and context manager.
  - `lookup_article(article_no: int) -> list[CatalogHit]` uses search.
  - `fetch_products(technical_article_nos: Sequence[str]) -> list[dict]` returns raw product dicts (batch, chunks of 50).
  - `fetch_prices(...) -> list[PriceQuote]` built on `fetch_products`; `quote_from_product(dict) -> PriceQuote`.
  - `CatalogHit` gains no new fields. Category and food/frozen flags are read from the raw dict by `catalog.mapping`.
  - `backoff.py`: `blocked_until(conn, source) -> datetime | None`, `record_block(conn, source, status, retry_after: int | None, now: datetime) -> datetime`, `clear(conn, source)`.
- Tests (MockTransport, `sleep` stubbed to record delays):
  - `test_api_key_read_from_model_json_and_sent`
  - `test_401_rereads_key_once_then_succeeds`
  - `test_second_401_raises`
  - `test_456_raises_source_blocked`
  - `test_html_body_raises_source_blocked`
  - `test_delay_between_calls_is_5_to_8_seconds`
  - `test_batch_is_chunked_by_50`
  - `test_quote_from_product_reads_price_unit_and_promo` (basicPrice 1.49 → 149, measurementUnitPrice/Unit, inPromo/isPromoActive)
  - `test_backoff_doubles_and_caps_at_24h`
  - `test_backoff_honours_retry_after`
- Commit: `feat(pricing): Colruyt API client with polite pacing and persisted backoff`.

### Task A2: Mapping job

**Files:** Create `colruyt_intel/catalog/__init__.py`, `colruyt_intel/catalog/mapping.py`; test `tests/test_mapping.py`.

**Interfaces:**
- Consumes: `ColruytApiSource` (any `PriceSource`-like object with `fetch_products` and `lookup_article`), the backoff functions, `receipt_lines`.
- Produces:
  - `sync_products_from_receipts(conn) -> int`: insert or update `products` (one per `article_no`, `name` = latest raw label) and `label_aliases`. Returns the number of new products.
  - `map_products(conn, source, *, now) -> MappingReport(mapped_exact: int, mapped_search: int, needs_review: int, unmatched: int, blocked: bool, remaining: int)`.

Algorithm:
1. Skip entirely if `blocked_until` is in the future.
2. Step 1, batch: call `fetch_products` with all unmapped article numbers. A product whose `commercialArticleNumber` (or `technicalArticleNumber`) equals our number is mapped, with confidence 1.0.
3. Step 2, search: call `lookup_article(n)` for each remaining number. A hit with `commercialArticleNumber == n` gets confidence 0.95. Otherwise the best hit by token overlap between the receipt label and `LongName` (lower-cased, accents stripped, units like `1l`/`500g` kept as tokens) is stored with that overlap as its confidence. Confidence < 0.8 means `needs_review`. No hit at all means `mapping_status='unmatched'`.
4. Store `technical_article_no`, `content`, `measurement_unit`, `category` (= `topCategoryName`), and `is_perishable` (= `IsFoodArticle and not IsFrozenArticle and topCategory in PERISHABLE_CATEGORIES`, where `PERISHABLE_CATEGORIES` = Zuivel, Groenten en fruit, Vlees, Vis, Brood en ontbijt, Kaas, Charcuterie, Verse maaltijden; unknown categories are treated as perishable).
5. On `SourceBlocked`: call `record_block`, set `blocked=True`, keep what was mapped and stop.

Tests:
- `test_sync_creates_one_product_per_article_with_latest_label`
- `test_exact_batch_match_maps_with_confidence_1`
- `test_search_match_on_commercial_number`
- `test_low_overlap_needs_review`
- `test_no_hit_is_unmatched`
- `test_confirmed_mapping_is_never_overwritten`
- `test_block_keeps_progress_and_resumes_after_backoff`
- `test_dairy_is_perishable_frozen_is_not`

Commit: `feat(catalog): map receipt articles to Colruyt catalog`.

## Track B (subagent, worktree `phase3-patterns`)

### Task B1: Pattern functions (pure)

**Files:** Create `colruyt_intel/patterns/__init__.py`, `patterns/model.py`; test `tests/test_patterns.py`.

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) Purchase(day: date, qty: float)`: one per receipt, with quantities of the same article on the same receipt summed.
  - `@dataclass(frozen=True) Pattern(trips, median_interval_days, iqr_days, cadence, typical_qty, typical_weekday, units_per_day, last_bought: date, runs_out_on: date | None, explanation: dict)`.
  - `compute_pattern(purchases: list[Purchase], *, holiday_gap_days: int = 35) -> Pattern`.

Rules (spec §7):
- Gaps > 35 days are excluded and listed in `explanation["excluded_gaps"]`.
- Cadence: 1 trip → `one-off`. Otherwise, if IQR > median → `irregular`. Otherwise the median gap decides: 5–9 → `weekly`, 10–18 → `biweekly`, 19–40 → `monthly`, anything else → `irregular`. A median < 5 also counts as `weekly`.
- `typical_qty` = median qty per trip. `typical_weekday` = most common weekday (0 = Monday).
- `units_per_day` = qty of all purchases except the last ÷ the days covered by the included gaps. It is `None` for one-off products.
- `runs_out_on` = last_bought + ceil(last qty ÷ units_per_day).
- `explanation` = `{"gaps": [...], "excluded_gaps": [...], "rule": "median 7 d, IQR 0 d → weekly", "consumption": "33 units over 112 days → 0.29/day"}`.

Tests (dates from the real pattern, values exact):
- `test_weekly_staple` (Fridays 7 days apart → weekly, median 7)
- `test_holiday_gap_is_excluded` (12/06, 19/06, 18/08, 21/08, 28/08 → the 60-day gap is excluded and the product stays weekly)
- `test_biweekly` (every 14 days)
- `test_irregular_when_iqr_exceeds_median`
- `test_one_off_has_no_rate_or_run_out`
- `test_weighed_quantities_in_kg` (1.394 + 1.343 summed per trip)
- `test_run_out_date` (12 milk every 14 days → 12/14 per day → runs out 14 days after the last purchase)
- `test_explanation_mentions_rule`

Commit: `feat(patterns): explainable cadence and consumption model`.

### Task B2: Trip typing + recompute job

**Files:** Create `colruyt_intel/patterns/trips.py`, `patterns/recompute.py`; test `tests/test_recompute.py`.

**Interfaces:**
- Consumes: `compute_pattern`; tables `receipts`, `receipt_lines`, `products`, `trips`, `product_patterns`.
- Produces:
  - `classify_trip(lines: int, paid_cents: int, days_since_prev_big: int | None) -> str`: `top_up` when lines < 20; otherwise `biweekly` when 10 ≤ days_since_prev_big ≤ 18, else `big_weekly`. (Real data: top-ups have 5–14 lines; big shops have 29–51.)
  - `recompute_trips(conn) -> None` (all receipts; cheap).
  - `recompute_patterns(conn, article_nos: Iterable[int] | None = None, *, now: datetime) -> int`: `None` means all. Writes `product_patterns` for products that exist in `products`, sets `model_version="1"` and `recomputed_at`, and returns the number of rows written.

Tests:
- `test_classify_trip_rules` (5 lines → top_up; 45 lines 7 d → big_weekly; 45 lines 14 d → biweekly)
- `test_recompute_only_touches_given_articles` (`recomputed_at` of the other rows unchanged)
- `test_recompute_writes_explanation_json`

Commit: `feat(patterns): trip types and incremental pattern recompute`.

## Orchestrator (main session, after both tracks merge)

### Task C: Wire-up, CLI, real run

**Files:** Modify `colruyt_intel/cli.py`, `colruyt_intel/ingest/importer.py` (or the CLI loop) and `pyproject.toml` (add httpx); test `tests/test_cli.py`.

- After an import with ≥1 new receipt: `sync_products_from_receipts`, `recompute_trips`, `recompute_patterns(affected article_nos)`. The spec's incremental learning: an affected product is any article on a newly imported receipt.
- New commands:
  - `python -m colruyt_intel.cli map` (prints the `MappingReport`)
  - `python -m colruyt_intel.cli patterns [--all]` (the cadence table: per cadence class, count; then staples sorted by trips: label, cadence, median gap, typical qty, units/day, runs out on, mapping status)
  - `python -m colruyt_intel.cli recompute`
- Makefile: `map`, `patterns`.
- Tests:
  - `test_import_triggers_pattern_recompute` (after import, `product_patterns` has rows for the fixture articles)
  - `test_patterns_command_prints_cadence_table` (uses fixture DB; the output contains `weekly`/`one-off` counts)
- Real run (not committed):
  1. `make patterns`. Expect about 27 weekly staples and no product with ≥10 trips showing as irregular because of the holiday gap.
  2. `make map`: one batch call plus searches for the misses. Report exact/search/review/unmatched counts. If Colruyt blocks us, report how far it got and when it will resume.
  3. Show you the cadence table and the mapping report for the Phase 3 check.

Commit: `feat(cli): map and patterns commands; recompute after import`.
