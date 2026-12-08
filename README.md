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
| Receipts | All receipts; drag-and-drop upload of new PDFs (multi-file) |
| Review mappings | Products the app couldn't match to Colruyt's catalog with confidence — confirm, ignore or pick the right one |
| Crawler status | Nightly runs, failures, blocks and backoff; "Run now" |

How the numbers are made is deliberately simple statistics, so every number can be explained (see
[docs/superpowers/specs/2026-12-08-colruyt-intel-design.md](docs/superpowers/specs/2026-12-08-colruyt-intel-design.md) §7):

- **Cadence** per product from the gaps between purchases (holiday gaps > 35 days ignored): weekly (median 5–9 d), biweekly (10–18), monthly (19–40), irregular, one-off.
- **Consumption** = what you bought ÷ days it lasted → **runs out on** date.
- **Next trip** = your usual weekday after the last trip (Friday for this household).
- **Basket** = weekly/biweekly/monthly products that are due or run out before the trip; stopped products (not bought for 2.5× their usual gap) are left out.
- **Prices** = latest nightly price (≤ 3 days old), else the last price on a receipt (the list price before Colruyt's bulk discount).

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
| `make import DIR=~/Downloads/colruyt` | Import every receipt PDF in a folder (idempotent; prints a summary) |
| `make map` | Match receipt article numbers to Colruyt's catalog (calls colruyt.be, 5–8 s apart) |
| `make patterns` | Print the cadence table (`uv run python -m colruyt_intel.cli patterns --all` for every product) |
| `make recompute` | Recompute trip types and all patterns |
| `make crawl` | One price crawl now (`crawl --once`) |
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
| Upload says "failed: no text layer" | The PDF is a scan/photo. Download the receipt PDF from the Colruyt Xtra app instead. |
| Crawler status shows "blocked" | Colruyt refused requests. Nothing to do: the app waits and retries automatically. Predictions use receipt prices meanwhile. |
| Products stay "pending" mapping | Mapping continues a few products per night until done. `make map` runs it now (it stops politely if blocked). |
| Wrong product match | Review mappings → pick the right candidate, or ignore the product. Your choice is never overwritten. |
