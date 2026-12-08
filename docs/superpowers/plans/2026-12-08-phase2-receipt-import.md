# Phase 1 commit + Phase 2 (Receipt parser & import) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Commit the shared contracts, then import the 21 Colruyt receipt PDFs into SQLite with a validated, idempotent parser and a `make import DIR=…` command that prints a summary.

**Architecture:** Python package `colruyt_intel`. `ingest/pdf_text.py` turns a PDF into normalised layout text per page (pdfplumber). `ingest/receipt_parser.py` is a pure function from page texts to a `ParsedReceipt`. `ingest/importer.py` hashes, dedupes, stores the PDF and writes rows. `cli.py` drives the bulk import and the summary.

**Tech Stack:** Python 3.13, uv, pdfplumber, python-dotenv, stdlib sqlite3 + logging, pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-colruyt-intel-design.md`

## Global Constraints

- Python `>=3.13`, uv with a committed `uv.lock`; run everything with `uv run python -m …` from the repo root.
- Settings: frozen dataclass `Settings.from_env()`, `.env` + `.env-template`, all vars prefixed `COLRUYT_`, all defaulted.
- DB: stdlib sqlite3, `CREATE TABLE IF NOT EXISTS` + `_migrate()`; default data dir `~/.local/share/colruyt-intel` (Linux) / `~/Library/Application Support/colruyt-intel` (macOS), overridable with `COLRUYT_DATA_DIR`; DB file `COLRUYT_DB_FILE` (default `<data_dir>/colruyt.db`).
- Logging format `"%(asctime)s - %(process)d - %(name)s - %(levelname)s - %(message)s"` to stderr + `logs/colruyt.log` (RotatingFileHandler, 5 × 5 MB).
- Never commit real receipts, PDFs or `.env`. Test fixtures are synthetic text in the observed format.
- Money is stored as integer cents; quantities as float (kg to 3 decimals).
- Tests: pytest, no network, real SQLite on `tmp_path`, names `test_<behaviour>`.

## Review Focus

1. Same receipt imported twice (same file or re-downloaded with different bytes): must say "duplicate", never add rows. → Task 3 tests.
2. A receipt that doesn't balance or has an unknown line: must be stored with `status='mismatch'` and the difference, and the unknown text logged, never dropped. → Task 2 + 3 tests.
3. Bulk-discount line at the top of page 2 belonging to the last item of page 1. → Task 2 test.
4. A non-receipt PDF or a PDF with no text layer: reported as failed with a clear reason; the batch continues. → Task 3 + 4 tests.
5. Weighed articles repeated (one line per bag) must stay separate lines, not merged. → Task 2 test.

---

### Task 1: Scaffold + shared contracts (commit with the design doc)

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env-template`, `Makefile`, `.github/workflows/tests.yml`
- Create: `colruyt_intel/__init__.py`, `colruyt_intel/settings.py`, `colruyt_intel/logging_setup.py`
- Create: `colruyt_intel/db/__init__.py`, `colruyt_intel/db/schema.py`
- Create: `colruyt_intel/models.py`, `colruyt_intel/pricing/__init__.py`, `colruyt_intel/pricing/source.py`
- Test: `tests/test_settings.py`, `tests/test_schema.py`

**Interfaces:**
- Produces:
  - `Settings` (frozen dataclass): `data_dir: Path`, `db_file: Path`, `receipts_dir: Path` (= data_dir/"receipts"), `place_id: int` (`COLRUYT_PLACE_ID`, 474), `run_at: tuple[str, ...]` (`COLRUYT_RUN_AT`, "03:00"), `timezone: str` ("Europe/Brussels"), `snapshot_retention_days: int` (21), `port: int` (`COLRUYT_PORT`, 8097), `log_dir: Path` ("logs"). `Settings.from_env() -> Settings`.
  - `setup_logging(log_dir: Path, name: str = "colruyt") -> None`.
  - `connect(db_file: Path) -> sqlite3.Connection` (row_factory=Row, foreign_keys ON, WAL) and `init_db(conn) -> None` creating every table in spec §6, with uk-agents' crawl contract columns on `crawl_runs` / `crawl_run_sites`.
  - `models.py`: `@dataclass(frozen=True) ParsedLine(line_no:int, tva:str|None, article_no:int, raw_label:str, qty:float, is_weighed:bool, unit_price_net_cents_milli:int, amount_cents:int, bulk_discount_cents:int=0, xtra_discount_cents:int=0, xtra_code:str|None=None, page:int=1)` — unit price kept in tenths of a cent (`0,887` → 887) because receipts print 3 decimals; property `list_unit_price_cents_milli` = round((amount+bulk)/qty·10).
  - `ParsedReceipt(purchased_at: datetime, weekday_label:str, store_name:str, store_address:str, store_code:str|None, cashier:str|None, lines:tuple[ParsedLine,...], food_inc_cents:int, total_merchandise_cents:int, deposits_cents:int, paid_cents:int, bulk_discount_total_cents:int, xtra_discount_total_cents:int, payments:tuple[tuple[str,int],...], pages:int, unparsed:tuple[str,...])` with `computed_paid_cents` (Σamount − Σxtra) and `mismatch_cents` (paid − computed).
  - `pricing/source.py`: `@dataclass(frozen=True) PriceQuote(technical_article_no:str, price_cents:int, unit_price_cents:int|None, unit:str|None, promo_active:bool, promo_text:str|None, promo_end:date|None, available:bool)`; `class SourceBlocked(Exception)` (with `status:int`, `retry_after:int|None`); `class PriceSource(Protocol)`: `name: str`, `lookup_article(article_no:int) -> list[CatalogHit]`, `fetch_prices(technical_article_nos: Sequence[str]) -> list[PriceQuote]`; `CatalogHit(technical_article_no, commercial_article_no, name, content, measurement_unit, is_weighed)`.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_settings.py
def test_defaults_without_env(monkeypatch, tmp_path):
    for k in list(os.environ):
        if k.startswith("COLRUYT_"): monkeypatch.delenv(k)
    monkeypatch.setenv("COLRUYT_DATA_DIR", str(tmp_path))
    s = Settings.from_env()
    assert s.db_file == tmp_path / "colruyt.db"
    assert s.receipts_dir == tmp_path / "receipts"
    assert (s.place_id, s.port, s.snapshot_retention_days, s.timezone) == (474, 8097, 21, "Europe/Brussels")

# tests/test_schema.py
def test_init_db_is_idempotent_and_creates_all_tables(tmp_path):
    conn = connect(tmp_path / "t.db"); init_db(conn); init_db(conn)
    names = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"receipts","receipt_lines","products","label_aliases","product_variants","trips",
            "product_patterns","price_snapshots","price_changes","crawl_runs","crawl_run_sites",
            "source_backoff"} <= names

def test_crawl_runs_has_my_stats_contract_columns(tmp_path):
    conn = connect(tmp_path / "t.db"); init_db(conn)
    cols = {r[1] for r in conn.execute("pragma table_info(crawl_runs)")}
    assert {"id","started_at","finished_at","status","error","trigger"} <= cols
    cols = {r[1] for r in conn.execute("pragma table_info(crawl_run_sites)")}
    assert {"run_id","site","status","pages","found","new","indexed","detail"} <= cols

def test_receipts_unique_on_hash_and_natural_key(tmp_path):
    # inserting a second row with same file_sha256 or same natural_key raises sqlite3.IntegrityError
```

- [ ] **Step 2: Run** `uv run python -m pytest -q` → FAIL (import errors).
- [ ] **Step 3: Implement** the files above. `.gitignore`: `.env`, `*.pdf`, `data/`, `logs/`, `.venv/`, `__pycache__/`, `web/node_modules/`, `web/dist/`. `Makefile`: `test`, `import` (`uv run python -m colruyt_intel.cli import "$(DIR)"`). CI: checkout, setup uv, `uv sync --locked`, `uv run python -m pytest -q` on push/PR.
- [ ] **Step 4: Run** `uv run python -m pytest -q` → PASS.
- [ ] **Step 5: Commit** design doc, plan and scaffold: `git commit -m "chore: scaffold colruyt-intel with shared schema and PriceSource contract"`.

### Task 2: PDF text + receipt parser

**Files:**
- Create: `colruyt_intel/ingest/__init__.py`, `colruyt_intel/ingest/pdf_text.py`, `colruyt_intel/ingest/receipt_parser.py`
- Create fixtures: `tests/fixtures/receipt_big_2pages.txt`, `receipt_topup_vouchers.txt`, `receipt_mismatch.txt` (synthetic; pages separated by a line `=== page N`)
- Test: `tests/test_receipt_parser.py`

**Interfaces:**
- Consumes: `ParsedLine`, `ParsedReceipt` (Task 1).
- Produces: `extract_pages(path: Path) -> list[str]` (pdfplumber `extract_text(layout=True)`, runs of ≥2 spaces collapsed to two spaces, blank lines dropped; raises `NoTextLayer` when every page is empty); `parse_receipt(pages: list[str]) -> ParsedReceipt` (raises `NotAReceipt` when no `DD/MM/YYYY HH:MM` header line or no `A PAYER` footer).

Rules the parser encodes (from the 21-receipt analysis, normalised layout text):
- Header: `^(Lundi|Mardi|Mercredi|Jeudi|Vendredi|Samedi|Dimanche) (\d\d/\d\d/\d{4}) (\d\d:\d\d)` → purchased_at (Europe/Brussels, naive local). Store name = text before `Tél. boucherie` on the next line; address = the next two lines' text before the opening-hours columns; cashier = last token group after `Heures d'ouverture:`…`Votre caissier :` (on the following line's tail; `None` if not found).
- Item line: `^(?:([AC])\s+)?(\d{3,6})\s+(.+?)\s{2}(\d+)\s(\d+,\d{2,3})\s{2}(-?\d+,\d{2})$`; weighed (after `ARTICLES AU POIDS`): `…\s{2}(\d+,\d{3})kg\s(\d+,\d{2})\s(\d+,\d{2})$`.
- `Réduction sur vos achats en grande quantité:€ X (déjà déduit)` → bulk_discount on the **last item line seen**, including across pages.
- `(?:[AC]\s+)?Réduction\s{2}(B\d+)\s+([\d,]+%)\s{2}(-\d+,\d{2})` → xtra discount + code on the last item line.
- Footer: line containing `FOOD INC` + `A PAYER` → next line's four `€ x` values in order food, merchandise, deposits, paid. Store code = last 4-digit group of the line matching `^\d+ \d+ \d{3}\.\d\d\.\d\d (\d{4})`. Payments = lines `<METHOD>  €  x` before `Total payé`; `Total payé` − `Remboursement` must equal paid.
- Ignored (not unparsed): page header blurb, header boxes, table header lines, promo box text, `Extra point avec Greenscore`, `Ticket parking`, `Votre réduction totale…`, `(déjà calculée…)`, `Réduction totale avec Xtra`, conditions page. Any other line between the table header and the footer goes into `unparsed`.

- [ ] **Step 1: Write failing tests** (fixture values copied from the real 12/06 layout, labels/amounts changed)

```python
def test_header_fields(big): assert (big.purchased_at, big.store_name, big.store_code, big.cashier) == (datetime(2026,6,12,9,56), "CADI WOLUWE-ST-P", "3108", "aurelien")
def test_unit_line_with_three_decimal_price(big): l = line(big, 17691); assert (l.qty, l.unit_price_net_cents_milli, l.amount_cents) == (12, 887, 1064)
def test_bulk_discount_attaches_to_previous_item(big): assert line(big, 29750).bulk_discount_cents == 38
def test_bulk_discount_at_top_of_page_two_attaches_to_last_item_of_page_one(big): ...
def test_xtra_reduction_with_and_without_tva_letter(big): assert line(big, 346337).xtra_discount_cents == 516 and line(big, 346337).xtra_code == "B100237"
def test_weighed_lines_kept_separate(big): assert [l.qty for l in big.lines if l.article_no == 8099] == [1.394, 1.343, 1.020]
def test_footer_totals_and_balance(big): assert (big.total_merchandise_cents, big.paid_cents, big.mismatch_cents) == (19309, 17760, 0)
def test_multiple_payments(topup): assert topup.payments == (("EV MONIZZE", 7921), ("BANCONTACT", 2215))
def test_greenscore_and_parking_lines_are_ignored(topup): assert topup.unparsed == ()
def test_mismatch_is_reported_not_raised(mismatch): assert mismatch.mismatch_cents != 0
def test_unknown_line_goes_to_unparsed(mismatch): assert "SOMETHING ODD" in mismatch.unparsed[0]
def test_not_a_receipt_raises(): with pytest.raises(NotAReceipt): parse_receipt(["hello"])
def test_list_price_adds_back_bulk_discount(big): assert line(big, 29750).list_unit_price_cents_milli == 794  # (199+38)/3
```

- [ ] **Step 2: Run** `uv run python -m pytest tests/test_receipt_parser.py -q` → FAIL.
- [ ] **Step 3: Implement** `pdf_text.py` and `receipt_parser.py` (line-oriented state machine: header → table → weighed → footer).
- [ ] **Step 4: Run** → PASS. Then a smoke check on one real PDF (not committed): `uv run python -c "…parse_receipt(extract_pages(p))…"` shows mismatch 0.
- [ ] **Step 5: Commit** `feat(ingest): parse Colruyt receipt PDFs into validated receipts`.

### Task 3: Idempotent importer

**Files:**
- Create: `colruyt_intel/ingest/importer.py`
- Test: `tests/test_importer.py`

**Interfaces:**
- Consumes: `extract_pages`, `parse_receipt`, `connect`, `init_db`, `Settings.receipts_dir`.
- Produces: `@dataclass ImportResult(path: Path, status: Literal["imported","duplicate","mismatch","failed"], receipt_id: int|None, reason: str|None)`; `import_file(conn, path: Path, receipts_dir: Path, *, extractor=extract_pages) -> ImportResult`.

Behaviour: sha256 of bytes → existing `file_sha256` → `duplicate`. Parse; natural key = `f"{store_code}|{purchased_at:%Y-%m-%dT%H:%M}|{paid_cents}"` → existing → `duplicate`. In one transaction: copy PDF to `receipts_dir/<sha256>.pdf`, insert `receipts` (status `ok` or `mismatch`, `mismatch_cents`, `parser_version="1"`, payments JSON, unparsed JSON) and `receipt_lines`. `NoTextLayer`/`NotAReceipt`/any parse exception → `failed` with reason, nothing written, logged with `log.exception` for unexpected errors.

- [ ] **Step 1: Failing tests** (`extractor` stubbed to return fixture pages)
  - `test_import_writes_receipt_and_lines` (1 receipt row, line count == len(parsed.lines), PDF copied under sha name)
  - `test_same_file_twice_is_duplicate` (second status `duplicate`, still 1 row)
  - `test_same_receipt_different_bytes_is_duplicate_by_natural_key`
  - `test_mismatch_is_stored_with_status` (status `mismatch`, `mismatch_cents` stored)
  - `test_unreadable_pdf_fails_without_writing` (extractor raises `NoTextLayer` → `failed`, 0 rows, no file copied)
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(ingest): idempotent receipt import with hash and natural-key dedupe`.

### Task 4: Import CLI + summary

**Files:**
- Create: `colruyt_intel/cli.py`, `colruyt_intel/ingest/summary.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `import_file`, `Settings`, `setup_logging`.
- Produces: `python -m colruyt_intel.cli import DIR [--db PATH]` (non-recursive `*.pdf`/`*.PDF`, sorted); exit code 0 even when some files fail, 2 when DIR missing. `build_summary(conn) -> Summary` and `format_summary(summary, results) -> str`.

Summary prints: imported / duplicate / mismatch / failed counts (+ each failure's file and reason, each mismatch's € difference); date range; trips per store; total spend and per month; distinct articles; top 20 articles by number of trips with median gap in days and last unit price. (Cadence classes come in Phase 3.)

- [ ] **Step 1: Failing tests**: `test_cli_imports_folder_and_prints_summary` (tmp dir with 2 fake PDFs, extractor patched; output contains `imported: 2`, date range, `CADI WOLUWE-ST-P`), `test_cli_second_run_reports_duplicates`, `test_cli_missing_dir_exits_2`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** full suite → PASS.
- [ ] **Step 5: Commit** `feat(cli): bulk receipt import with summary`.

### Task 5: Run on the 21 real receipts (no commit of data)

- [ ] `make import DIR=/Users/uzairkamal/Downloads/colryut` → expect `imported: 21`, `mismatch: 0`, `failed: 0`, range 12/06/2026–04/12/2026, 212 distinct articles, total € 1 937,69.
- [ ] Run it again → `duplicate: 21`.
- [ ] Any mismatch/unparsed: fix the parser with a new synthetic fixture test first, re-run.
- [ ] `git status` shows no PDFs/DB. Report the summary to the user for the Phase 2 check.
