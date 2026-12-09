# Colruyt Intel

Personal shopping intelligence for Colruyt (Belgium). It learns your shopping pattern from your
receipts (kassatickets), checks Colruyt's prices for the products you buy every night, predicts your
next basket and what it will cost, and tells you when to **buy now**, **delay** or **buy in bulk**.

Runs on the home server (`len-srv`) at **https://colruyt.kamtechsolutions.eu**, behind Cloudflare Zero Trust.

```
receipt PDFs ──► parser ──► receipts + lines ──► product master ──► pattern model
                                                     │  (article no → Colruyt catalog)   │ cadence, run-out date
                                                     ▼                                    ▼
                               nightly crawler ──► price snapshots ──► price changes ──► basket prediction + advice
                               (Colruyt API, polite)   (21 days)        (forever)             │
                                                                                               ▼
                                                                         FastAPI  ──►  React UI (6 screens)
```

## What it does

| Screen | What you see |
|---|---|
| Dashboard | Next trip (date, type), predicted basket cost; next vs this week vs last week; what last week's basket would cost at today's prices |
| Advice | Buy now (promo / promo ending / price drop), Delay (price just rose and you're not running out), Bulk (bigger pack is cheaper per unit and you'll use it in time) — each with reason, € saved, confidence |
| Products | Every product you bought: cadence, run-out date, price history chart (receipts + nightly prices), change log |
| Receipts | All receipts; drag-and-drop upload of new PDFs or photos of paper receipts (multi-file) |
| Review mappings | Products the app couldn't match to Colruyt's catalog with confidence — confirm, ignore or pick the right one |
| Crawler status | Nightly runs, failures, blocks and backoff; "Run now" |

How the numbers are made is deliberately simple statistics, so every number can be explained (see
[docs/superpowers/specs/2026-12-08-colruyt-intel-design.md](docs/superpowers/specs/2026-12-08-colruyt-intel-design.md) §7):

- **Cadence** per product from the gaps between purchases (holiday gaps > 35 days ignored): weekly (median 5–9 d), biweekly (10–18), monthly (19–40), irregular, one-off.
- **Consumption** = what you bought ÷ days it lasted → **runs out on** date.
- **Next trip** = your usual weekday after the last trip (Friday for this household).
- **Basket** = weekly/biweekly/monthly products that are due or run out before the trip; stopped products (not bought for 2.5× their usual gap) are left out.
- **Prices** = latest nightly price (≤ 3 days old), else the last price on a receipt (the list price before Colruyt's bulk discount).
- Only products seen on **4 or more trips** are predicted, in whole pieces (or kg for weighed products).

### How accurate is it?

Backtest on the real receipts (Dec 2026): for each of the last 6 Friday shops, the model learned only from
the receipts before it and predicted that trip.

| | Result |
|---|---|
| Next-trip day | right 6 out of 6 |
| Basket cost | mean absolute error ≈ €15 on baskets of €81–135 |
| Biggest miss | −€43 on 13/11 (a one-off €38 non-food stock-up) |

Expect the estimate to be within about €10–15 on a normal week; one-off stock-ups are not predictable.

## Photos and scanned receipts

A receipt PDF from the Xtra app has text in it and is read exactly. A **photo** of a paper receipt
(JPG/PNG/WebP, or a phone scan saved as PDF, which is only a picture inside a PDF) is read with
**OCR** (`colruyt_intel/ingest/ocr.py` + `ocr_parser.py`, needs Tesseract with French and Dutch):

1. The photo is cut to the paper, straightened, shadows are removed and it is enlarged.
2. Tesseract reads 4 differently cleaned versions of it; each makes different mistakes.
3. The readings of each line are voted on and must satisfy **qty × unit price = amount**
   (weight × €/kg for weighed items). If no reading does, one-digit OCR mix-ups (3↔8, 1↔4, 5↔6…)
   are tried.
4. The lines must add up to **A PAYER**; if not, the unsure lines' other readings are tried.
5. Article numbers already seen on earlier receipts win over a near miss, with their usual label;
   a known store code gives the usual store name.

When all checks pass the receipt is stored as `ok`; otherwise as `mismatch`, with the unsure
lines listed. OCR receipts have `parser_version = 'ocr-1'`. Reading one photo takes about 15 s.

## The nightly job

At `COLRUYT_RUN_AT` (03:00) the app, in this order:

1. **Crawls prices** for every mapped product and known pack-size variant (batches of 25 — Colruyt returns at most 25 per call), stores one snapshot per product per day and records price/promo changes.
2. **Maps up to 20 pending products** to the catalog (new ones get their first price the next night) and fills missing product info (frozen flag, image, category).
3. Discovers a few bigger/smaller pack sizes for bulk advice, applies retention, and writes a **DB backup** (`backups/colruyt-YYYY-MM-DD.db`, 14 kept).

Prices go first because Colruyt blocks after roughly **50 calls an hour** (HTTP 456). A normal night needs about
10–35 calls. After a restart a missed night is caught up at once; "Run now" in the UI (15-minute cooldown) or
`make crawl` runs the same job.

## Setup (development)

Needs Python 3.13 + [uv](https://docs.astral.sh/uv/), and [bun](https://bun.sh) for the UI.

```bash
uv sync
cp .env-template .env          # all settings have defaults; adjust if needed
(cd web && bun install && bun run build)
make test
```

## Commands

| Command | What it does |
|---|---|
| `make import DIR=~/Downloads/colruyt` | Import every receipt PDF/photo (JPG, PNG, WebP) in a folder (idempotent; prints a summary) |
| `make map` | Match receipt article numbers to Colruyt's catalog (calls colruyt.be, 5–8 s apart) |
| `make patterns` | Print the cadence table (`uv run python -m colruyt_intel.cli patterns --all` for every product) |
| `make recompute` | Recompute trip types and all patterns |
| `make crawl` | Run the nightly job now (`crawl --once`): prices, then pending mappings, backup |
| `make purge` | Apply retention (old snapshots and crawl runs) |
| `make test` | Python tests (`cd web && bun run test` for the UI) |
| `uv run python -m colruyt_intel.main` | Run the app (API + UI + nightly scheduler) on `127.0.0.1:8097` |

## Settings (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `COLRUYT_DATA_DIR` | `~/.local/share/colruyt-intel` (macOS: `~/Library/Application Support/colruyt-intel`) | DB, stored receipt PDFs, backups |
| `COLRUYT_DB_FILE` | `<data dir>/colruyt.db` | SQLite database |
| `COLRUYT_PLACE_ID` | `474` | Colruyt store for prices (474 = Sint-Pieters-Woluwe, Pierre De Cockstraat 5) |
| `COLRUYT_LANG` | `fr` | Catalog language (fr matches the French receipts) |
| `COLRUYT_RUN_AT` | `03:00` | Nightly crawl time(s), comma-separated |
| `COLRUYT_TIMEZONE` | `Europe/Brussels` | Timezone for the schedule and "today" |
| `COLRUYT_SNAPSHOT_RETENTION_DAYS` | `21` | Keep raw nightly prices this long (14–21); price *changes* are kept forever |
| `COLRUYT_HOST` / `COLRUYT_PORT` | `127.0.0.1` / `8097` | Where the app listens |
| `COLRUYT_LOG_DIR` | `logs` | `colruyt.log`, rotated 5 × 5 MB |

## Data and privacy

- Receipt PDFs and the database stay in the data dir; they are never committed (`.gitignore`). Tests use synthetic receipts.
- The app only talks to colruyt.be for the products you bought, a few calls a night, ≥ 5 s apart. If Colruyt refuses (HTTP 403/405/429/456) it stops and backs off (1 h, doubling up to 24 h) — it never tries to get around the block. While blocked, predictions use receipt prices.
- Colruyt's terms limit reuse of their data; this is a private, low-volume personal tool. Don't publish the data.

## Deployment

See [deployment/README.md](deployment/README.md): native uv + `deploy.sh` loop under a systemd user unit
(same as my-stats/sysdash), Cloudflare Tunnel hostname + Zero Trust Access, backups.

## Troubleshooting

| Symptom | What to do |
|---|---|
| A receipt is flagged "mismatch" | Its lines don't add up to the total, or it has a line the parser didn't recognise. Open it in Receipts; the unknown lines are listed. Report the line so the parser can learn it. |
| Photo receipt shows status "mismatch" | OCR could not make the lines add up to A PAYER. Open the receipt: the lines it was unsure about are listed. Retake the photo (flat, dark background, no flash) and upload again, or use the Xtra app PDF. |
| Upload says "tesseract is not installed" | Install OCR on the server: `sudo apt install tesseract-ocr tesseract-ocr-fra tesseract-ocr-nld`. |
| Crawler status shows "blocked" | Colruyt refused requests. Nothing to do: the app waits and retries automatically. Predictions use receipt prices meanwhile. |
| Products stay "pending" mapping | Mapping continues a few products per night until done. `make map` runs it now (it stops politely if blocked). |
| Wrong product match | Review mappings → pick the right candidate, or ignore the product. Your choice is never overwritten. Until you confirm, an uncertain match (confidence < 0.8) is never used for prices — the receipt price is used instead. |
| Crawler status shows "N of M products not returned" | Colruyt didn't return those products for your store (out of range, or the match is wrong). They use receipt prices; check them in Review mappings. |
