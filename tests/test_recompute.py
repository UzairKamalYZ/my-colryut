import json
from datetime import datetime

from colruyt_intel.patterns.recompute import recompute_patterns, recompute_trips
from colruyt_intel.patterns.trips import classify_trip

BANANAS = 4001
MILK = 5002
COFFEE = 6003


def _receipt(conn, purchased_at: str, lines: list[tuple[int, float, bool]], paid_cents: int = 1000) -> int:
    """Insert a receipt with (article_no, qty, is_weighed) lines; returns its id."""
    cur = conn.execute(
        """insert into receipts (file_sha256, natural_key, purchased_at, store_name, total_merchandise_cents,
           paid_cents, status, parser_version, imported_at)
           values (?, ?, ?, 'Woluwe', ?, ?, 'ok', 'test', '2026-12-08T00:00:00+00:00')""",
        (f"sha-{purchased_at}", f"key-{purchased_at}", purchased_at, paid_cents, paid_cents),
    )
    conn.executemany(
        """insert into receipt_lines (receipt_id, line_no, article_no, raw_label, qty, is_weighed,
           unit_price_net_milli, list_unit_price_milli, amount_cents) values (?, ?, ?, ?, ?, ?, 1000, 1000, 100)""",
        [(cur.lastrowid, i + 1, art, f"ART {art}", qty, int(w)) for i, (art, qty, w) in enumerate(lines)],
    )
    conn.commit()
    return cur.lastrowid


def _product(conn, article_no: int) -> int:
    cur = conn.execute("insert into products (article_no, name) values (?, ?)", (article_no, f"ART {article_no}"))
    conn.commit()
    return cur.lastrowid


def _filler(n: int) -> list[tuple[int, float, bool]]:
    return [(9000 + i, 1, False) for i in range(n)]


def test_classify_trip_rules():
    assert classify_trip(5, 1200, 3) == "top_up"
    assert classify_trip(5, 1200, None) == "top_up"
    assert classify_trip(45, 10200, 7) == "big_weekly"
    assert classify_trip(45, 10200, 14) == "biweekly"
    assert classify_trip(45, 10200, None) == "big_weekly"
    assert classify_trip(20, 5000, 10) == "biweekly"
    assert classify_trip(19, 5000, 10) == "top_up"
    assert classify_trip(45, 10200, 18) == "biweekly"
    assert classify_trip(45, 10200, 19) == "big_weekly"


def test_recompute_trips_types_every_receipt_by_calendar_days(conn):
    big1 = _receipt(conn, "2026-06-12T18:00", _filler(45), 10200)
    top = _receipt(conn, "2026-06-16T10:00", _filler(5), 1200)
    # 9 days 15 h after big1, but 10 calendar days → biweekly
    big2 = _receipt(conn, "2026-06-22T09:00", _filler(40), 9800)
    big3 = _receipt(conn, "2026-06-29T09:30", _filler(42), 10100)

    recompute_trips(conn)
    recompute_trips(conn)  # idempotent

    rows = {r["receipt_id"]: (r["trip_type"], r["basket_cents"]) for r in conn.execute("select * from trips")}
    assert rows == {
        big1: ("big_weekly", 10200),
        top: ("top_up", 1200),
        big2: ("biweekly", 9800),
        big3: ("big_weekly", 10100),
    }


def test_recompute_only_touches_given_articles(conn):
    milk, coffee = _product(conn, MILK), _product(conn, COFFEE)
    for d in ("2026-06-12T10:00", "2026-06-19T10:00", "2026-06-26T10:00"):
        _receipt(conn, d, [(MILK, 12, False), (COFFEE, 1, False)])
    first, second = datetime(2026, 12, 8, 3, 0), datetime(2026, 12, 9, 3, 0)

    assert recompute_patterns(conn, now=first) == 2
    assert recompute_patterns(conn, [MILK], now=second) == 1

    stamps = {r["product_id"]: r["recomputed_at"] for r in conn.execute("select * from product_patterns")}
    assert stamps == {milk: second.isoformat(timespec="seconds"), coffee: first.isoformat(timespec="seconds")}


def test_recompute_skips_articles_without_product(conn):
    _product(conn, MILK)
    _receipt(conn, "2026-06-12T10:00", [(MILK, 12, False), (COFFEE, 1, False)])

    assert recompute_patterns(conn, now=datetime(2026, 12, 8, 3, 0)) == 1
    assert recompute_patterns(conn, [COFFEE], now=datetime(2026, 12, 8, 3, 0)) == 0


def test_recompute_writes_explanation_json(conn):
    bananas = _product(conn, BANANAS)
    # one line per weighed bag: two bags on each receipt are one purchase of 2.737 kg
    for d in ("2026-06-12T18:00", "2026-06-19T09:00", "2026-06-26T09:00"):
        _receipt(conn, d, [(BANANAS, 1.394, True), (MILK, 12, False), (BANANAS, 1.343, True)])

    recompute_patterns(conn, [BANANAS], now=datetime(2026, 12, 8, 3, 0))

    row = conn.execute("select * from product_patterns where product_id = ?", (bananas,)).fetchone()
    assert row["trips"] == 3
    assert row["cadence"] == "weekly"
    assert row["median_interval_days"] == 7  # calendar days, although 18:00 → 09:00 is < 7×24 h
    assert abs(row["typical_qty"] - 2.737) < 1e-9
    assert row["typical_weekday"] == 4
    assert row["last_bought"] == "2026-06-26"
    assert row["runs_out_on"] == "2026-07-03"
    assert row["model_version"] == "1"
    assert row["recomputed_at"] == "2026-12-08T03:00:00"
    explanation = json.loads(row["explanation"])
    assert explanation["rule"] == "median 7 d, IQR 0 d → weekly"
    assert explanation["consumption"] == "5.474 kg over 14 days → 0.39 kg/day"
    assert explanation["gaps"] == [7, 7]
