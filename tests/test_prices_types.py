from datetime import date

from colruyt_intel.pricing.prices import CurrentPrice, VariantPrice


def test_price_types_are_frozen_value_objects():
    p = CurrentPrice(product_id=1, price_cents=149, unit_price_cents=149, unit="L", promo_active=False,
                     promo_text=None, promo_end=None, source="crawl", as_of=date(2026, 12, 8),
                     price_14d_ago_cents=None)
    v = VariantPrice(technical_article_no="1", name="x", content="2L", unit_size=2.0, unit="L",
                     price_cents=279, unit_price_cents=140)
    assert p == CurrentPrice(**p.__dict__) and v.unit_size == 2.0
