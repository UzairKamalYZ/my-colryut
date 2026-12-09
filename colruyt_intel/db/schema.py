"""SQLite schema. Tables are created if missing; columns are only ever added (see _migrate).

Times: receipts.purchased_at is naive local time (Europe/Brussels, as printed on the receipt);
every other timestamp is UTC ISO with seconds and offset; *_day / *_on columns are ISO dates.

crawl_runs / crawl_run_sites follow the uk-agents contract that my-stats reads:
add columns, never rename or drop.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
create table if not exists receipts (
    id integer primary key,
    file_sha256 text not null unique,
    natural_key text not null unique,
    purchased_at text not null,
    store_code text,
    store_name text not null,
    store_address text,
    cashier text,
    total_merchandise_cents integer not null,
    food_inc_cents integer,
    deposits_cents integer,
    bulk_discount_cents integer not null default 0,
    xtra_discount_cents integer not null default 0,
    paid_cents integer not null,
    payments text,
    pages integer,
    status text not null check (status in ('ok', 'mismatch')),
    mismatch_cents integer not null default 0,
    unparsed text,
    parser_version text not null,
    pdf_path text,
    imported_at text not null
);

create table if not exists receipt_lines (
    id integer primary key,
    receipt_id integer not null references receipts(id) on delete cascade,
    line_no integer not null,
    page integer not null default 1,
    tva text,
    article_no integer not null,
    raw_label text not null,
    qty real not null,
    is_weighed integer not null default 0,
    unit_price_net_milli integer not null,
    list_unit_price_milli integer not null,
    amount_cents integer not null,
    bulk_discount_cents integer not null default 0,
    xtra_discount_cents integer not null default 0,
    xtra_code text,
    unique (receipt_id, line_no)
);
create index if not exists receipt_lines_article on receipt_lines(article_no);

create table if not exists products (
    id integer primary key,
    article_no integer not null unique,
    name text not null,
    technical_article_no text,
    content text,
    measurement_unit text,
    category text,
    is_perishable integer,
    mapping_confidence real,
    mapping_status text not null default 'auto'
        check (mapping_status in ('auto', 'confirmed', 'unmatched', 'ignored')),
    confirmed_at text
);

create table if not exists label_aliases (
    raw_label text not null,
    product_id integer not null references products(id) on delete cascade,
    primary key (raw_label, product_id)
);

create table if not exists product_variants (
    id integer primary key,
    product_id integer not null references products(id) on delete cascade,
    technical_article_no text not null,
    name text,
    content text,
    unit_size real,
    unit text,
    unique (product_id, technical_article_no)
);

create table if not exists trips (
    receipt_id integer primary key references receipts(id) on delete cascade,
    trip_type text not null check (trip_type in ('big_weekly', 'biweekly', 'top_up')),
    basket_cents integer not null
);

create table if not exists product_patterns (
    product_id integer primary key references products(id) on delete cascade,
    trips integer not null,
    median_interval_days real,
    iqr_days real,
    cadence text check (cadence in ('weekly', 'biweekly', 'monthly', 'irregular', 'one-off')),
    typical_qty real,
    typical_weekday integer,
    units_per_day real,
    last_bought text,
    runs_out_on text,
    explanation text,
    model_version text not null,
    recomputed_at text not null
);

create table if not exists price_snapshots (
    id integer primary key,
    product_id integer references products(id) on delete cascade,
    technical_article_no text not null,
    place_id integer not null,
    price_cents integer,
    unit_price_cents integer,
    unit text,
    promo_active integer not null default 0,
    promo_text text,
    promo_end text,
    available integer not null default 1,
    crawled_at text not null
);
create index if not exists price_snapshots_lookup on price_snapshots(technical_article_no, crawled_at);

create table if not exists price_changes (
    id integer primary key,
    product_id integer references products(id) on delete cascade,
    technical_article_no text not null,
    field text not null check (field in ('price', 'promo')),
    old_value text,
    new_value text,
    delta_cents integer,
    delta_pct real,
    changed_at text not null
);

create table if not exists crawl_runs (
    id integer primary key,
    started_at text not null,
    finished_at text,
    status text not null,
    error text,
    trigger text not null default 'schedule',
    products_ok integer not null default 0,
    products_failed integer not null default 0,
    blocked integer not null default 0
);

create table if not exists crawl_run_sites (
    run_id integer not null references crawl_runs(id) on delete cascade,
    site text not null,
    status text not null,
    pages integer not null default 0,
    found integer not null default 0,
    new integer not null default 0,
    indexed integer not null default 0,
    detail text,
    primary key (run_id, site)
);

create table if not exists source_backoff (
    source text primary key,
    blocked_until text,
    level integer not null default 0,
    last_status integer
);
"""

# Columns added after the first release: (table, column, definition).
MIGRATIONS: list[tuple[str, str, str]] = [
    ("price_snapshots", "crawl_day", "text"),
    ("products", "image_url", "text"),
    ("products", "variants_checked_at", "text"),
    ("products", "is_frozen", "integer"),
    ("products", "catalog_name", "text"),
]

# Indexes that depend on migrated columns.
POST_MIGRATION = """
create unique index if not exists price_snapshots_day
    on price_snapshots(technical_article_no, place_id, crawl_day);
"""


def connect(db_file: Path, *, check_same_thread: bool = True) -> sqlite3.Connection:
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_file, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("pragma foreign_keys = on")
    conn.execute("pragma journal_mode = wal")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.executescript(POST_MIGRATION)
    conn.commit()


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, definition in MIGRATIONS:
        existing = {r[1] for r in conn.execute(f"pragma table_info({table})")}
        if column not in existing:
            conn.execute(f"alter table {table} add column {column} {definition}")
