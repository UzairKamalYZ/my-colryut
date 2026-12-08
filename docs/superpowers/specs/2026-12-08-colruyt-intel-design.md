# colruyt-intel — Conventions, Plan & Data Model (Phase 1)

Status: **draft, waiting for approval**. **[DECIDED]** = chosen by you on 2026-12-08; **[my call]** = defaults I chose that you can override.

## 1. Why

Learn my Colruyt shopping pattern from receipts, track nightly prices for the things I actually buy, and tell me what next week's basket will cost and whether to **delay**, **buy now** or **buy in bulk**. Used on a phone in the shop.

## 2. Conventions found

| Topic | uk-agents (`~/work/my-property-agent`) | sysdash | my-stats | my-medicines | kamtech-solutions | → colruyt-intel |
|---|---|---|---|---|---|---|
| Language | Python 3.13, uv | Python stdlib, no deps | Python ≥3.12, uv, FastAPI | Node, no deps | TS, React 19, bun | **Python 3.13 + uv + FastAPI** |
| DB | SQLite stdlib, `CREATE IF NOT EXISTS` + `_migrate()` ALTERs | SQLite `data/energy.db` | reads others' SQLite read-only | JSON file | — | **SQLite stdlib, same migrate style**, `~/.local/share/colruyt-intel/colruyt.db` (`COLRUYT_DB_FILE`) |
| Scheduler | hand-written loop, `CRAWLER_RUN_AT`, `zoneinfo`, catch-up after restart, `run-now` file + 15 min cooldown | — | triggers "Run now" via file | — | — | **Copy uk-agents scheduler**; `COLRUYT_RUN_AT=03:00`, `Europe/Brussels` |
| Crawl politeness | 1 site at a time, 8–16 s delay, robots.txt, back off 60 min → ×2 → 24 h on 401/403/429/503/bot page, persisted; "back off, never evade" | — | — | — | — | Same, plus Colruyt specifics (§4) |
| Logging | stdlib text `asctime - pid - name - level - msg`, `logs/*.log` rotating 5×5 MB | `print(flush)` | `logging.getLogger` | — | — | **uk-agents format** |
| Config | `.env` + `.env-template`, frozen dataclass `Settings.from_env()`, prefixed vars, all defaulted | unit `Environment=` | unit `Environment=` | compose | — | **`.env` + `.env-template`, `COLRUYT_` prefix** |
| Tests | pytest, network mocked, real SQLite on `tmp_path`, CI on push | unittest | pytest + httpx | — | — | **pytest, same rules, GitHub Actions** |
| Entry points | `python -m pkg.main`, `--once`, no Makefile | `python3 app.py` | uvicorn | node | bun scripts | `python -m colruyt_intel.<x>` + thin **Makefile** because you asked for `make import` **[my call]** |
| Deploy | `deploy.sh` loop under systemd user unit: poll `main` 60 s → ff → `uv sync --locked` → pytest → restart → health → rollback | same pattern | same, port 8093 on 172.17.0.1, behind Caddy (Docker) | **Docker + compose**, systemd timer auto-deploy, `127.0.0.1:8052`, **Cloudflare Tunnel public hostname + Zero Trust Access** (dashboard) | Cloudflare Worker | **Native uv + `deploy.sh` loop under systemd user unit, like sysdash/my-stats [DECIDED]**; deploy also runs `bun install --frozen-lockfile && bun run build` for the UI |
| Auth | — | CSRF header only | CSRF header `X-Requested-With` | Zero Trust Access (email policy) | — | No in-app login; **Zero Trust Access** on `colruyt.kamtechsolutions.eu` + CSRF header on POST |
| Health | — | `/api/stats` | `/healthz` → `{"ok":true}` | — | — | `GET /healthz` |
| UI | Streamlit | one static `index.html`, inline CSS/JS | one static `index.html`, hand-drawn SVG charts, light/dark | static | TanStack Start + Tailwind v4 + shadcn new-york + recharts | **React 19 + Vite SPA + Tailwind v4 + shadcn new-york + recharts, tokens copied from kamtech-solutions [DECIDED]**; built to `web/dist`, served by FastAPI; TanStack Router + Query (no SSR) |
| Theme | — | Sora/Manrope, `#615fff` | Sora/Manrope self-hosted, `#615fff`, `--soft #eef2ff`, `--ink-1 #1e1a4d` | — | "Indigo Edge", Sora/Manrope, primary `oklch(0.585 0.233 277)` ≈ `#6366f1`, radius 0.5rem, shadows elegant/lift | kamtech tokens; brand **`#615fff`** to match the other home-server apps (visually ≈ #6366f1) **[my call]** |
| Ports taken | 8000, 8501 | 8087 | 8090 (dev), 8093 | 8052 | — | **8097** **[my call]** |
| Tiles | — | — | `EMBEDS` array in `app/static/index.html` (`id,title,src,external,label,desc,teaser`) + `ICONS`; crawler stats read from a DB contract (`crawl_runs`, `crawl_run_sites`) | — | — | `external: true` tile + optional new `Stat` for our crawl runs |

Repo/package: repo dir is `my-colryut` (typo); app & package name **`colruyt_intel`** / "Colruyt Intel". Rename the repo to `colruyt-intel` whenever you like **[my call]**.

## 3. What the receipts tell us (21 PDFs, 12/06–04/12/2026)

- All French, layout-stable, 1–3 pages; **every receipt balances to the cent**: Σ line amounts = TOTAL MARCHANDISES; + negative `Réduction B…` lines = A PAYER = Total payé. Bulk-discount lines are informational ("déjà déduit").
- **Each line has a Colruyt commercial article number** → mapping to the catalog is mostly exact by number, not fuzzy label matching. Fuzzy/“Review mappings” is the fallback for misses (weighed produce, discontinued items, number ≠ technical number).
- 790 lines, **212 articles**, 70 staples (≥3 trips), 27 on ≥10 trips. 4 stores: Woluwe-St-P (13 trips, footer code 3108), Roodebeek (6), Evere, Kraainem.
- Pattern: **Friday big shop** (17/21 trips, median gap 7 days, avg ≈ €102, ~42 lines) + rare top-ups (€12–60). ≈ €400/month. Milk in bulk every 2–3 weeks; non-food stocked up on Xtra promos.
- Parser traps: text extraction scrambles footer order (use `pdfplumber` with layout; derive A PAYER from `Total payé − Remboursement`); printed unit price is **net of bulk discount** → store list price = (amount + bulk discount)/qty separately; weighed section `ARTICLES AU POIDS` with one line per bag; bulk-discount line can cross a page break; `Réduction` TVA letter optional; mojibake in labels; non-item lines (Greenscore points, parking ticket); file names are MMDDYYYY → always use the printed date.

## 4. Colruyt price source (verified 2026-12-08)

- Public website API key in `https://www.colruyt.be/content/clp/nl.model.json` (`X-CG-APIKey`), re-read on 401.
- My store: **placeId 474 / branchId 3108** (matches receipt footer). Configurable `COLRUYT_PLACE_ID`.
- `GET apip.colruyt.be/.../product-search-prs?searchTerm=<articleNo>&placeId=474` → one-time mapping commercial → technical article number.
- `GET apip.colruyt.be/.../api/products?placeId=474&dataGroup=ALL&technicalArtNos=a,b,c` → nightly batch: `basicPrice`, `measurementUnitPrice/Unit`, `isPromoActive`, `inPromo`, `isAvailable`, `content`, `GTIN`. Promo end dates via the promotion endpoint (to verify in Phase 4).
- ~150 products ⇒ a handful of batch calls a night, ≥5 s apart (robots.txt `crawl-delay: 5`), realistic UA + Origin/Referer, no `isAvailable` filter.
- Risks: Imperva bot protection; others report HTTP **456** blocks after 10–20 anonymous calls and work around it with headless-browser cookies. Colruyt terms (as summarised by a third party) forbid storing their data in a database without permission — personal low-volume use is a grey zone. **Back off only [DECIDED]**: plain HTTP (httpx); on 401→re-read key once; on 403/405/429/456/non-JSON → stop the run, persist backoff 60 min ×2 up to 24 h, show it on Crawler status; predictions fall back to last receipt list prices. No headless browser, proxies or CAPTCHA solving.
- `PriceSource` interface: `ColruytApiSource` (default); a second implementation can be added later (e.g. colruyt-prijzen.nasaj.be history).

## 5. Architecture

```
colruyt_intel/
  settings.py          Settings.from_env(), COLRUYT_* vars
  db/                  schema.py (+ _migrate), repositories
  ingest/              pdf_text.py, receipt_parser.py, importer.py (idempotent, CLI)
  catalog/             mapping.py (article no → technical no, confidence), variants.py
  patterns/            cadence.py, trips.py, consumption.py   (pure functions)
  pricing/             source.py (PriceSource), colruyt_api.py, crawler.py, changes.py, retention.py
  scheduling/          schedule.py, runtime.py (copied from uk-agents)
  predict/             basket.py, advice.py                    (pure functions)
  api/                 FastAPI app: /healthz, /api/*, upload, static UI
  main.py              web + scheduler service
  cli.py               import / crawl --once / recompute / purge
web/                   React + Vite + Tailwind v4 + shadcn UI (bun)
deployment/            deploy.sh, colruyt-intel.service, README.md (native uv, like my-stats)
tests/                 fixtures/ (synthetic receipts only), test_*.py
```

One process runs the API + the scheduler thread (simpler than two services); `cli.py` covers bootstrap and manual runs.

## 6. Data model (SQLite)

| Table | Key columns | Notes |
|---|---|---|
| `receipts` | id, `file_sha256` UNIQUE, store_code, store_name, purchased_at, total_merchandise, xtra_discount, bulk_discount, food_inc, paid, payments (json), pages, `natural_key` UNIQUE (store_code+purchased_at+paid), status `ok`/`mismatch`, mismatch_cents, parser_version, pdf_path, imported_at | Idempotency on hash **and** natural key |
| `receipt_lines` | id, receipt_id, line_no, tva, article_no, raw_label, qty, is_weighed, unit_price_net, list_unit_price, amount, bulk_discount, xtra_discount, xtra_code | Xtra lines attached to the item above |
| `products` | id, article_no UNIQUE (commercial), name, technical_article_no, content, measurement_unit, category, is_perishable, mapping_confidence, mapping_status `auto`/`confirmed`/`unmatched`/`ignored`, confirmed_at | `confirmed` is never overwritten |
| `label_aliases` | raw_label, product_id | same number, different spellings |
| `product_variants` | product_id, technical_article_no, name, content, unit size | other pack sizes for bulk advice |
| `trips` | receipt_id, trip_type `big_weekly`/`biweekly`/`top_up`, basket_cost | |
| `product_patterns` | product_id, trips, median_interval_days, iqr_days, cadence, typical_qty, typical_weekday, units_per_day, last_bought, runs_out_on, explanation (json), model_version, recomputed_at | recomputed only for affected products |
| `price_snapshots` | product_id, technical_article_no, price, unit_price, unit, promo_active, promo_text, promo_end, available, crawled_at | purge after `COLRUYT_SNAPSHOT_RETENTION_DAYS` (default 21, 14–21) |
| `price_changes` | product_id, field (`price`/`promo`), old, new, delta_eur, delta_pct, changed_at | forever; compares against last known snapshot |
| `crawl_runs` | id, started_at, finished_at, status, error, trigger, products_ok, products_failed, blocked | **same columns as uk-agents' contract** so my-stats can read it; extra columns are additive; 90-day retention |
| `crawl_run_sites` | run_id, site (`colruyt-474`), status, pages, found, new, indexed, detail | contract table for my-stats |
| `source_backoff` | source, blocked_until, level, last_status | persisted backoff like uk-agents |

## 7. Model & prediction (explainable stats, no ML)

- **Cadence** per product from inter-purchase intervals (gaps > 35 days from holidays are excluded and noted): weekly (median 5–9 d), biweekly (10–18), monthly (19–40), irregular (IQR > median), one-off (1 trip).
- **Consumption** = units bought (excluding the last purchase) / days covered → `runs_out_on` = last_bought + last_qty / rate.
- **Trip type**: rule-based on line count + spend + weekday (a 2-cluster split is enough for this data), with a cost average per type.
- **Next trip**: the most common weekday after the last trip (today: Friday); trip type = big weekly unless a top-up pattern appears.
- **Predicted basket**: weekly/biweekly products due by the next trip, plus products whose `runs_out_on` ≤ next trip + 7 days; qty = typical qty. Cost = qty × latest snapshot price (fall back to the last receipt list price, labelled as such).
- **Dashboard comparisons**: predicted vs this week vs last week (€, %), and "same basket, new prices" gain/loss.
- **Advice**:
  - *Delay*: price rose ≥ X % in the last 14 days and run-out is > next trip.
  - *Buy now*: promo active, promo ends before the next trip, or price dropped ≥ X %.
  - *Bulk*: variant with lower unit price, non-perishable, consumed before a shelf-life proxy per category.
  - Every advice carries reason, € saved, confidence (based on #trips and IQR).

## 8. UI

Six screens from the brief: Dashboard, Advice, Products (price chart + cadence + run-out), Receipts (+ drag-and-drop multi upload), Review mappings, Crawler status. Mobile-first, EUR in `fr-BE`/`nl-BE` format (`€ 1.234,56`), light/dark.

```
┌──────────────────────────┐
│ Colruyt Intel        ☰   │
│ Next trip  Fri 11 Dec    │
│ Big weekly · 41 items    │
│ € 104,30   ▲ € 3,12 (3%) │
│ vs this week € 101,18    │
│ Price effect  +€ 1,40    │
├──────────────────────────┤
│ Buy now (3) · Delay (2)  │
│ Bulk (1)                 │
└──────────────────────────┘
```

## 9. Deployment & integration

- `colruyt.kamtechsolutions.eu` → Cloudflare Tunnel public hostname + Zero Trust Access application (email policy), documented as manual dashboard steps in `deployment/README.md` (that's how `meds.kamtechsolutions.eu` is done; there's no tunnel config in any repo).
- Data: `~/.local/share/colruyt-intel/` (DB + `receipts/` PDFs); backup = `sqlite3 .backup` nightly to a dated file + copy PDFs, documented.
- my-stats: separate commit in `~/work/my-stats` adding an `EMBEDS` entry (`external: true`, teaser = `/api/summary` next-trip cost) + icon; optionally a `ColruytCrawler` Stat reading our `crawl_runs`.
- Real receipts and `.env` gitignored; tests use synthetic fixtures generated from the observed format.

## 10. Phases (each ends with your check)

1. This doc → **your OK**
2. Parser + `make import DIR=…` → run on your 21 PDFs, summary + parse errors
3. Mapping (via search API, ~212 lookups spread over a few nights or one slow run) + pattern model → cadence table
4. Crawler + retention + change detection → one manual run
5. Prediction + advice engine with unit tests on fixed fake data
6. UI with the kamtech theme
7. Deployment + my-stats tile (separate commit in my-stats)
8. README

Parallel work (as you asked): after this doc, commit shared contracts (schema, DTOs, `PriceSource`) on `main`; then Wave 2 subagents in worktrees for parser (2), crawler (4), UI shell (6, mocked API), deployment (7); Wave 3 for mapping/patterns, prediction/advice and UI wiring. Phase gates still apply: I show you each phase's result before merging the next.

## 11. Non-goals

- No whole-catalog crawling, no proxies/CAPTCHA solving/stealth, no in-app login, no ML black box, no shopping-list ordering via Colruyt Collect & Go.
