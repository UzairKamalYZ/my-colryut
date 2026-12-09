from datetime import date

from colruyt_intel.ingest.importer import import_file
from colruyt_intel.insights import last_week_lines, load_states, load_trips, receipt_totals
from colruyt_intel.learning import learn
from tests.conftest import fixture_pages


def _import(conn, tmp_path, name, content):
    p = tmp_path / f"{name}.pdf"
    p.write_bytes(content)
    import_file(conn, p, tmp_path / "r", extractor=lambda path: fixture_pages(name))


def test_load_states_and_trips_from_db(conn, tmp_path):
    _import(conn, tmp_path, "receipt_big_2pages.txt", b"%PDF-1")
    _import(conn, tmp_path, "receipt_topup_vouchers.txt", b"%PDF-2")
    learn(conn, None)
    with conn:
        conn.execute("update products set is_perishable = 0, is_frozen = 0, content = '1L' where article_no = 17691")
    states = {s.article_no: s for s in load_states(conn)}
    milk = states[17691]
    assert (milk.name, milk.is_weighed, milk.is_perishable, milk.is_frozen, milk.content) == (
        "EVERYDAY Lait entier brique 1L", False, False, False, "1L")
    assert (milk.cadence, milk.trips, milk.last_bought) == ("one-off", 1, date(2026, 6, 12))
    apples = states[8099]
    assert apples.is_weighed is True and apples.is_perishable is None
    trips = load_trips(conn)
    assert [(t.day, t.weekday, t.trip_type) for t in trips] == [
        (date(2026, 6, 12), 4, "top_up"), (date(2026, 6, 23), 1, "top_up")]  # both < 20 lines


def test_ignored_products_are_left_out(conn, tmp_path):
    _import(conn, tmp_path, "receipt_big_2pages.txt", b"%PDF-1")
    learn(conn, None)
    with conn:
        conn.execute("update products set mapping_status = 'ignored' where article_no = 17691")
    assert 17691 not in {s.article_no for s in load_states(conn)}


def test_receipt_totals_and_last_week_lines(conn, tmp_path):
    _import(conn, tmp_path, "receipt_big_2pages.txt", b"%PDF-1")
    learn(conn, None)
    assert receipt_totals(conn) == [(date(2026, 6, 12), 5389)]
    rows = last_week_lines(conn, today=date(2026, 6, 17))  # week of 08/06–14/06
    milk_id = conn.execute("select id from products where article_no = 17691").fetchone()[0]
    assert (milk_id, 12, 89) in rows
    assert last_week_lines(conn, today=date(2026, 6, 30)) == []
