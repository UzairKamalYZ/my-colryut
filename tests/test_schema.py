import sqlite3

import pytest

from colruyt_intel.db.schema import connect, init_db

ALL_TABLES = {
    "receipts", "receipt_lines", "products", "label_aliases", "product_variants", "trips",
    "product_patterns", "price_snapshots", "price_changes", "crawl_runs", "crawl_run_sites",
    "source_backoff",
}


def _cols(conn, table):
    return {r[1] for r in conn.execute(f"pragma table_info({table})")}


def test_init_db_is_idempotent_and_creates_all_tables(tmp_path):
    conn = connect(tmp_path / "t.db")
    init_db(conn)
    init_db(conn)
    names = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert ALL_TABLES <= names


def test_crawl_tables_keep_my_stats_contract_columns(tmp_path):
    conn = connect(tmp_path / "t.db")
    init_db(conn)
    assert {"id", "started_at", "finished_at", "status", "error", "trigger"} <= _cols(conn, "crawl_runs")
    assert {"run_id", "site", "status", "pages", "found", "new", "indexed", "detail"} <= _cols(
        conn, "crawl_run_sites"
    )


def _insert_receipt(conn, sha, key):
    conn.execute(
        "insert into receipts (file_sha256, natural_key, purchased_at, store_name, paid_cents,"
        " total_merchandise_cents, status, parser_version, imported_at)"
        " values (?, ?, '2026-06-12T09:56', 'X', 1, 1, 'ok', '1', '2026-12-08T00:00:00')",
        (sha, key),
    )


def test_receipts_unique_on_hash(tmp_path):
    conn = connect(tmp_path / "t.db")
    init_db(conn)
    _insert_receipt(conn, "a", "k1")
    with pytest.raises(sqlite3.IntegrityError):
        _insert_receipt(conn, "a", "k2")


def test_receipts_unique_on_natural_key(tmp_path):
    conn = connect(tmp_path / "t.db")
    init_db(conn)
    _insert_receipt(conn, "a", "k1")
    with pytest.raises(sqlite3.IntegrityError):
        _insert_receipt(conn, "b", "k1")


def test_migrations_add_phase4_columns_and_daily_snapshot_uniqueness(tmp_path):
    conn = connect(tmp_path / "t.db")
    init_db(conn)
    assert {"crawl_day"} <= _cols(conn, "price_snapshots")
    assert {"image_url", "variants_checked_at", "is_frozen"} <= _cols(conn, "products")
    row = ("123", 474, "2026-12-08", "2026-12-08T03:00:00+00:00")
    sql = "insert into price_snapshots (technical_article_no, place_id, crawl_day, crawled_at) values (?,?,?,?)"
    conn.execute(sql, row)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, row)


def test_migrations_upgrade_an_old_database(tmp_path):
    import sqlite3 as s
    old = s.connect(tmp_path / "old.db")
    old.executescript("create table products (id integer primary key, article_no integer not null unique, name text not null,"
                      " technical_article_no text, content text, measurement_unit text, category text, is_perishable integer,"
                      " mapping_confidence real, mapping_status text not null default 'auto', confirmed_at text);"
                      "create table price_snapshots (id integer primary key, product_id integer, technical_article_no text not null,"
                      " place_id integer not null, price_cents integer, unit_price_cents integer, unit text,"
                      " promo_active integer not null default 0, promo_text text, promo_end text,"
                      " available integer not null default 1, crawled_at text not null);")
    old.close()
    conn = connect(tmp_path / "old.db")
    init_db(conn)
    assert "crawl_day" in _cols(conn, "price_snapshots")
