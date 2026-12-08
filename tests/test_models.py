from datetime import datetime

from colruyt_intel.models import ParsedLine, ParsedReceipt


def _line(**kw):
    base = dict(line_no=1, tva="A", article_no=29750, raw_label="concombre", qty=3, is_weighed=False,
                unit_price_net_milli=663, amount_cents=199)
    base.update(kw)
    return ParsedLine(**base)


def test_list_price_adds_back_bulk_discount():
    assert _line(bulk_discount_cents=38).list_unit_price_milli == 790  # (199+38)/3 = 79.0 cents


def test_list_price_equals_net_without_bulk_discount():
    assert _line(qty=2, unit_price_net_milli=1490, amount_cents=298).list_unit_price_milli == 1490


def test_receipt_mismatch_subtracts_xtra_discounts():
    lines = (_line(amount_cents=1549, xtra_discount_cents=516), _line(line_no=2, amount_cents=3098, xtra_discount_cents=1033))
    r = ParsedReceipt(purchased_at=datetime(2026, 6, 12, 9, 56), weekday_label="Vendredi", store_name="CADI WOLUWE-ST-P",
                      store_address=None, store_code="3108", cashier=None, lines=lines, food_inc_cents=0,
                      total_merchandise_cents=4647, deposits_cents=0, paid_cents=3098, bulk_discount_total_cents=0,
                      xtra_discount_total_cents=1549, payments=(("BANCONTACT", 3098),), pages=1, unparsed=())
    assert r.computed_paid_cents == 3098
    assert r.mismatch_cents == 0
