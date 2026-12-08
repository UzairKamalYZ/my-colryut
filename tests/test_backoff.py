from datetime import datetime, timedelta, timezone

from colruyt_intel.pricing.backoff import blocked_until, clear, record_block

NOW = datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc)
SRC = "colruyt-api"


def test_no_backoff_means_not_blocked(conn):
    assert blocked_until(conn, SRC) is None


def test_backoff_doubles_and_caps_at_24h(conn):
    waits = []
    for _ in range(8):
        until = record_block(conn, SRC, 456, None, NOW)
        waits.append(until - NOW)
    hours = [w / timedelta(hours=1) for w in waits]
    assert hours == [1, 2, 4, 8, 16, 24, 24, 24]
    assert blocked_until(conn, SRC) == NOW + timedelta(hours=24)
    row = conn.execute("select level, last_status from source_backoff where source = ?", (SRC,)).fetchone()
    assert (row["level"], row["last_status"]) == (8, 456)


def test_backoff_honours_retry_after(conn):
    assert record_block(conn, SRC, 429, 3 * 3600, NOW) == NOW + timedelta(hours=3)
    # A Retry-After shorter than our own backoff never shortens it.
    assert record_block(conn, SRC, 429, 60, NOW) == NOW + timedelta(hours=2)


def test_clear_resets_level(conn):
    record_block(conn, SRC, 456, None, NOW)
    record_block(conn, SRC, 456, None, NOW)
    clear(conn, SRC)
    assert blocked_until(conn, SRC) is None
    assert record_block(conn, SRC, 456, None, NOW) == NOW + timedelta(hours=1)
