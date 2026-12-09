from datetime import datetime, timezone

from colruyt_intel.pricing.retention import purge
from tests.seed import add_change, add_snapshot

NOW = datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc)


def _run(conn, started_at):
    with conn:
        rid = conn.execute("insert into crawl_runs (started_at, status) values (?, 'ok')", (started_at,)).lastrowid
        conn.execute("insert into crawl_run_sites (run_id, site, status) values (?, 'colruyt-474', 'ok')", (rid,))


def test_purge_removes_only_old_snapshots_and_runs(conn):
    add_snapshot(conn, "1", "2026-11-16", 100, crawled_at="2026-11-16T02:59:59+00:00")   # > 22 days: gone
    add_snapshot(conn, "1", "2026-11-17", 100, crawled_at="2026-11-17T03:00:00+00:00")   # exactly 21 days: kept
    add_snapshot(conn, "1", "2026-12-08", 100)
    _run(conn, "2026-09-08T02:59:00+00:00")   # > 90 days
    _run(conn, "2026-09-09T03:00:00+00:00")
    add_change(conn, "1", "2025-01-01T00:00:00+00:00", 100, 110)   # changes are kept forever

    assert purge(conn, now=NOW, snapshot_days=21) == (1, 1)

    days = [r[0] for r in conn.execute("select crawl_day from price_snapshots order by crawl_day")]
    assert days == ["2026-11-17", "2026-12-08"]
    assert conn.execute("select count(*) from crawl_runs").fetchone()[0] == 1
    assert conn.execute("select count(*) from crawl_run_sites").fetchone()[0] == 1
    assert conn.execute("select count(*) from price_changes").fetchone()[0] == 1


def test_purge_runs_days_is_configurable(conn):
    _run(conn, "2026-12-01T00:00:00+00:00")
    assert purge(conn, now=NOW, snapshot_days=21, runs_days=5) == (0, 1)
