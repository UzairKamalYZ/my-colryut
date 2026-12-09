from datetime import date

from colruyt_intel.pricing.prices import CurrentPrice, VariantPrice, current_prices, variant_prices
from tests.seed import add_change, add_product, add_receipt_line, add_snapshot

TODAY = date(2026, 12, 8)


def test_fresh_snapshot_is_the_current_price(conn):
    pid = add_product(conn, 26168, tech="26168")
    add_receipt_line(conn, 26168, "2026-12-04 18:00:00", 1450)
    add_snapshot(conn, "26168", "2026-12-07", 149, unit_price=149, unit="L",
                 promo=True, promo_text="-30%", promo_end="2026-12-15")
    assert current_prices(conn, today=TODAY)[pid] == CurrentPrice(
        product_id=pid, price_cents=149, unit_price_cents=149, unit="L", promo_active=True, promo_text="-30%",
        promo_end=date(2026, 12, 15), source="crawl", as_of=date(2026, 12, 7), price_14d_ago_cents=None)


def test_latest_snapshot_wins(conn):
    pid = add_product(conn, 26168, tech="26168")
    add_snapshot(conn, "26168", "2026-12-06", 139)
    add_snapshot(conn, "26168", "2026-12-08", 149)
    assert current_prices(conn, today=TODAY)[pid].price_cents == 149


def test_no_snapshot_falls_back_to_last_receipt_list_price(conn):
    pid = add_product(conn, 26168, tech="26168")
    add_receipt_line(conn, 26168, "2026-11-20 18:00:00", 1390)
    add_receipt_line(conn, 26168, "2026-12-04 18:00:00", 1455)   # 1.455 EUR -> 146 cents
    cp = current_prices(conn, today=TODAY)[pid]
    assert (cp.price_cents, cp.source, cp.as_of, cp.promo_active) == (146, "receipt", date(2026, 12, 4), False)
    assert cp.unit_price_cents is None and cp.unit is None


def test_snapshot_older_than_3_days_is_stale(conn):
    pid = add_product(conn, 26168, tech="26168")
    add_receipt_line(conn, 26168, "2026-12-04 18:00:00", 1450)
    add_snapshot(conn, "26168", "2026-12-04", 199)   # 4 days old
    cp = current_prices(conn, today=TODAY)[pid]
    assert (cp.price_cents, cp.source) == (145, "receipt")


def test_snapshot_exactly_3_days_old_is_used(conn):
    pid = add_product(conn, 26168, tech="26168")
    add_receipt_line(conn, 26168, "2026-12-04 18:00:00", 1450)
    add_snapshot(conn, "26168", "2026-12-05", 199)
    assert current_prices(conn, today=TODAY)[pid].source == "crawl"


def test_snapshot_without_price_falls_back(conn):
    pid = add_product(conn, 26168, tech="26168")
    add_receipt_line(conn, 26168, "2026-12-04 18:00:00", 1450)
    add_snapshot(conn, "26168", "2026-12-08", None)
    assert current_prices(conn, today=TODAY)[pid].source == "receipt"


def test_weighed_product_uses_price_per_kg(conn):
    pid = add_product(conn, 4100, tech="4100")
    add_receipt_line(conn, 4100, "2026-12-04 18:00:00", 1990, qty=0.734, weighed=True)
    add_snapshot(conn, "4100", "2026-12-08", 150, unit_price=205, unit="KG")
    cp = current_prices(conn, today=TODAY)[pid]
    assert (cp.price_cents, cp.unit_price_cents, cp.unit) == (205, 205, "KG")


def test_weighed_receipt_fallback_is_per_kg(conn):
    pid = add_product(conn, 4100)
    add_receipt_line(conn, 4100, "2026-12-04 18:00:00", 1990, qty=0.734, weighed=True)
    cp = current_prices(conn, today=TODAY)[pid]
    assert (cp.price_cents, cp.unit_price_cents, cp.unit, cp.source) == (199, 199, "KG", "receipt")


def test_product_without_any_price_is_absent(conn):
    add_product(conn, 1)
    assert current_prices(conn, today=TODAY) == {}


def test_price_14d_ago_from_snapshot_in_window(conn):
    pid = add_product(conn, 26168, tech="26168")
    add_snapshot(conn, "26168", "2026-11-20", 139)   # 18 days: outside
    add_snapshot(conn, "26168", "2026-11-23", 159)   # 15 days
    add_snapshot(conn, "26168", "2026-11-24", 169)   # 14 days: closest
    add_snapshot(conn, "26168", "2026-12-08", 179)
    assert current_prices(conn, today=TODAY)[pid].price_14d_ago_cents == 169


def test_price_14d_ago_from_price_change_when_snapshots_are_gone(conn):
    pid = add_product(conn, 26168, tech="26168")
    add_snapshot(conn, "26168", "2026-12-08", 179)
    add_change(conn, "26168", "2026-11-22T02:00:00+00:00", 149, 159)   # 16 days ago -> 159 in effect
    assert current_prices(conn, today=TODAY)[pid].price_14d_ago_cents == 159


def test_price_14d_ago_from_change_after_the_14th_day_uses_old_value(conn):
    pid = add_product(conn, 26168, tech="26168")
    add_snapshot(conn, "26168", "2026-12-08", 179)
    add_change(conn, "26168", "2026-11-26T02:00:00+00:00", 149, 159)   # 12 days ago -> 149 was in effect
    assert current_prices(conn, today=TODAY)[pid].price_14d_ago_cents == 149


def test_price_14d_ago_none_without_history(conn):
    pid = add_product(conn, 26168, tech="26168")
    add_snapshot(conn, "26168", "2026-12-08", 179)
    add_change(conn, "26168", "2026-12-01T02:00:00+00:00", 149, 179)   # 7 days: outside the window
    assert current_prices(conn, today=TODAY)[pid].price_14d_ago_cents is None


def test_price_14d_ago_for_weighed_uses_unit_price(conn):
    pid = add_product(conn, 4100, tech="4100")
    add_receipt_line(conn, 4100, "2026-12-04 18:00:00", 1990, qty=0.7, weighed=True)
    add_snapshot(conn, "4100", "2026-11-24", 100, unit_price=190, unit="KG")
    add_snapshot(conn, "4100", "2026-12-08", 100, unit_price=205, unit="KG")
    assert current_prices(conn, today=TODAY)[pid].price_14d_ago_cents == 190


def test_variant_prices_use_latest_snapshot_with_a_price(conn):
    pid = add_product(conn, 26168, tech="26168")
    with conn:
        conn.execute("""insert into product_variants (product_id, technical_article_no, name, content, unit_size, unit)
                        values (?, '26170', 'EVERYDAY yoghurt vol 6x1L', '6x1L', 6.0, 'L')""", (pid,))
        conn.execute("""insert into product_variants (product_id, technical_article_no, name, content, unit_size, unit)
                        values (?, '26171', 'never crawled', '2L', 2.0, 'L')""", (pid,))
    add_snapshot(conn, "26170", "2026-12-07", 799, unit_price=133, unit="L")
    add_snapshot(conn, "26170", "2026-12-08", 829, unit_price=138, unit="L")
    assert variant_prices(conn) == {pid: [VariantPrice("26170", "EVERYDAY yoghurt vol 6x1L", "6x1L", 6.0, "L", 829, 138)]}


def test_low_confidence_mapping_falls_back_to_the_receipt_price(conn):
    from datetime import date as _date
    from colruyt_intel.pricing.prices import current_prices
    pid = add_product(conn, 1, tech="111")
    add_receipt_line(conn, 1, "2026-12-04T10:00", 1490)
    add_snapshot(conn, "111", "2026-12-08", 999)
    with conn:
        conn.execute("update products set mapping_confidence = 0.3 where id = ?", (pid,))
    cp = current_prices(conn, today=_date(2026, 12, 9))[pid]
    assert (cp.source, cp.price_cents) == ("receipt", 149)
