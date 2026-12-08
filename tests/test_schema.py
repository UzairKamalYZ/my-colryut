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
