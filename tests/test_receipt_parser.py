from datetime import datetime
import pytest

from colruyt_intel.ingest.receipt_parser import NotAReceipt, parse_receipt
from tests.conftest import fixture_pages as _pages


def line(receipt, article_no):
    return next(l for l in receipt.lines if l.article_no == article_no)


@pytest.fixture
def big():
    return parse_receipt(_pages("receipt_big_2pages.txt"))


@pytest.fixture
def topup():
    return parse_receipt(_pages("receipt_topup_vouchers.txt"))


@pytest.fixture
def mismatch():
    return parse_receipt(_pages("receipt_mismatch.txt"))


def test_header_fields(big):
    assert (big.purchased_at, big.weekday_label, big.store_name, big.store_code, big.cashier) == (
        datetime(2026, 6, 12, 9, 56), "Vendredi", "CADI WOLUWE-ST-P", "3108", "aurelien")
    assert big.store_address == "PIERRE DE COCKSTRAAT 5, 1150 ST-PIETERS-WOLUWE"


def test_two_word_cashier_and_store_with_double_space(topup):
    assert (topup.store_name, topup.cashier, topup.store_code) == ("CADI ROODEBEEK", "sara st", "3102")


def test_unit_line_with_three_decimal_price(big):
    l = line(big, 17691)
    assert (l.tva, l.qty, l.unit_price_net_milli, l.amount_cents, l.is_weighed) == ("A", 12, 887, 1064, False)


def test_label_with_digits_is_kept_whole(big):
    assert line(big, 346341).raw_label == "L'OREAL Infinia Préférence Bruges 5"


def test_bulk_discount_attaches_to_previous_item(big):
    assert line(big, 29750).bulk_discount_cents == 38


def test_bulk_discount_at_top_of_page_two_attaches_to_last_item_of_page_one(big):
    l = line(big, 6814)
    assert (l.page, l.bulk_discount_cents) == (1, 10)


def test_xtra_reduction_with_and_without_tva_letter(big):
    assert (line(big, 346337).xtra_discount_cents, line(big, 346337).xtra_code) == (516, "B100237")
    assert line(big, 346341).xtra_discount_cents == 1033


def test_weighed_lines_kept_separate(big):
    bags = [l for l in big.lines if l.article_no == 8099]
    assert [l.qty for l in bags] == [1.394, 1.343, 1.020]
    assert all(l.is_weighed for l in bags)
    assert [l.unit_price_net_milli for l in bags] == [1630, 1630, 1630]
    assert bags[0].bulk_discount_cents == 10


def test_footer_totals_and_balance(big):
    assert (big.food_inc_cents, big.total_merchandise_cents, big.deposits_cents, big.paid_cents) == (
        2173, 6938, 0, 5389)
    assert (big.bulk_discount_total_cents, big.xtra_discount_total_cents) == (58, 1549)
    assert big.mismatch_cents == 0
    assert big.pages == 3
    assert big.unparsed == ()


def test_line_numbers_are_sequential(big):
    assert [l.line_no for l in big.lines] == list(range(1, 10))


def test_multiple_payments(topup):
    assert topup.payments == (("EV MONIZZE", 564), ("BANCONTACT", 314))
    assert topup.paid_cents == 878


def test_greenscore_and_parking_lines_are_ignored(topup):
    assert topup.unparsed == ()
    assert [l.article_no for l in topup.lines] == [13028, 1711, 29015]


def test_mismatch_is_reported_not_raised(mismatch):
    assert mismatch.mismatch_cents == 1


def test_unknown_line_goes_to_unparsed(mismatch):
    assert mismatch.unparsed == ("SOMETHING ODD 12",)


def test_not_a_receipt_raises():
    with pytest.raises(NotAReceipt):
        parse_receipt(["hello world"])


def test_page_break_between_footer_labels_and_values():
    page1, = _pages("receipt_topup_vouchers.txt")
    head, tail = page1.split("€ 5,64  € 8,78", 1)
    page2 = ("L'institut Quality Control vérifie l'exactitude\n41\n154.1\nT\n"
             "V Nø.art  Dénomination  Vidanges Quant. Prix unitaire Montant\nA  INC EUR INC EUR\n"
             "€ 5,64  € 8,78" + tail)
    r = parse_receipt([head.rstrip("\n"), page2])
    assert (r.food_inc_cents, r.total_merchandise_cents, r.paid_cents, r.mismatch_cents) == (564, 878, 878, 0)
    assert r.payments == (("EV MONIZZE", 564), ("BANCONTACT", 314))
