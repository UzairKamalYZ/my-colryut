from dataclasses import replace
from datetime import date

import pytest

from colruyt_intel.predict.advice import advise
from colruyt_intel.predict.types import CurrentPrice, NextTrip, ProductState, VariantPrice

TODAY = date(2026, 12, 8)  # Tuesday
NXT = NextTrip(day=date(2026, 12, 11), trip_type="big_weekly", reason="You shop on Fridays")


def state(product_id: int = 1, **kw) -> ProductState:
    base = ProductState(
        product_id=product_id, article_no=1000 + product_id, name=f"Product {product_id}",
        is_weighed=False, is_perishable=False, is_frozen=False, cadence="weekly", trips=10,
        median_interval_days=7, iqr_days=1, typical_qty=1, units_per_day=1 / 7,
        last_bought=date(2026, 12, 4), runs_out_on=date(2026, 12, 11), content=None,
    )
    return replace(base, **kw)


def price(product_id: int, price_cents: int | None, ago: int | None = None, **kw) -> CurrentPrice:
    base = CurrentPrice(
        product_id=product_id, price_cents=price_cents, unit_price_cents=None, unit=None,
        promo_active=False, promo_text=None, promo_end=None, source="crawl", as_of=TODAY,
        price_14d_ago_cents=ago,
    )
    return replace(base, **kw)


def variant(content: str | None, price_cents: int, **kw) -> VariantPrice:
    base = VariantPrice(technical_article_no=f"T-{content}", name=f"Pack {content}", content=content,
                        unit_size=None, unit=None, price_cents=price_cents, unit_price_cents=None)
    return replace(base, **kw)


def run(states, prices, variants=None):
    return advise(states, prices, variants or {}, NXT, TODAY)


# --- buy now: promo --------------------------------------------------------------------------

def test_promo_buy_now_saves_old_minus_promo_price_times_typical_qty():
    coffee = state(1, name="Coffee", typical_qty=2, runs_out_on=date(2026, 12, 11))
    promo = price(1, 349, ago=499, promo_active=True, promo_text="-30%", promo_end=date(2026, 12, 31))
    [a] = run([coffee], {1: promo})
    assert (a.kind, a.product_id, a.name, a.saving_cents) == ("buy_now", 1, "Coffee", 300)
    assert a.reason == "Promo −30% until 31/12; you'll need it by Fri 11/12"
    assert a.detail["trigger"] == "promo"
    assert a.detail["ends_soon"] is False


def test_promo_ending_within_a_week_of_next_trip_says_ends_soon():
    promo = price(1, 349, ago=499, promo_active=True, promo_end=date(2026, 12, 18))  # trip + 7
    [a] = run([state(1, runs_out_on=date(2026, 12, 14))], {1: promo})
    assert a.reason == "Promo −30% ends soon (18/12); you'll need it by Mon 14/12"
    assert a.detail["ends_soon"] is True


def test_promo_without_price_data_saves_one_cent_and_says_promo():
    promo = price(1, None, promo_active=True, promo_text="2+1 free")
    [a] = run([state(1, runs_out_on=None)], {1: promo})
    assert (a.kind, a.saving_cents, a.reason) == ("buy_now", 1, "Promo")
    assert a.detail["promo_text"] == "2+1 free"


def test_promo_on_one_off_product_gives_no_advice():
    promo = price(1, 349, ago=499, promo_active=True)
    assert run([state(1, cadence="one-off", trips=1, median_interval_days=None)], {1: promo}) == []


def test_promo_on_weighed_product_uses_kg_qty():
    cheese = state(1, is_weighed=True, typical_qty=0.45, runs_out_on=None)
    [a] = run([cheese], {1: price(1, 1599, ago=1999, promo_active=True)})  # €/kg
    assert a.saving_cents == 180   # 400 × 0.45


# --- buy now: price drop / delay: price rise ---------------------------------------------------

def test_price_drop_of_5_percent_or_more_is_buy_now():
    [a] = run([state(1, typical_qty=3)], {1: price(1, 229, ago=250)})
    assert (a.kind, a.saving_cents) == ("buy_now", 63)
    assert a.reason == "Price down 8% in 14 days (€2,50 → €2,29)"
    assert a.detail["trigger"] == "price_drop"


def test_price_drop_boundary():
    assert [a.kind for a in run([state(1)], {1: price(1, 190, ago=200)})] == ["buy_now"]  # exactly 5%
    assert run([state(1)], {1: price(1, 191, ago=200)}) == []                            # 4.5%


def test_price_rise_with_enough_at_home_is_delay():
    soap = state(1, typical_qty=2, runs_out_on=date(2026, 12, 14))
    [a] = run([soap], {1: price(1, 275, ago=250)})
    assert (a.kind, a.saving_cents) == ("delay", 50)
    assert a.reason == "Price up 10% in 14 days (€2,50 → €2,75); you have enough until Mon 14/12"


def test_no_delay_when_it_runs_out_by_the_next_trip_or_run_out_unknown():
    assert run([state(1, runs_out_on=date(2026, 12, 11))], {1: price(1, 275, ago=250)}) == []
    assert run([state(1, runs_out_on=None)], {1: price(1, 275, ago=250)}) == []


def test_small_rise_or_missing_history_gives_no_advice():
    assert run([state(1, runs_out_on=date(2026, 12, 20))], {1: price(1, 261, ago=250)}) == []
    assert run([state(1)], {1: price(1, 250, ago=None)}) == []
    assert run([state(1)], {}) == []


def test_lapsed_product_gets_no_advice():
    lapsed = state(1, last_bought=date(2026, 9, 18), runs_out_on=date(2026, 9, 25))
    assert run([lapsed], {1: price(1, 349, ago=499, promo_active=True)}) == []


# --- confidence --------------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("trips", "iqr", "expected"),
    [(8, 3, "high"), (12, 0, "high"), (8, 4, "medium"), (8, None, "medium"), (4, 1, "medium"),
     (3, 0, "low"), (2, None, "low")],
)
def test_confidence_from_trips_and_iqr(trips, iqr, expected):
    [a] = run([state(1, trips=trips, iqr_days=iqr)], {1: price(1, 229, ago=250)})
    assert a.confidence == expected


# --- bulk --------------------------------------------------------------------------------------

def toilet_paper(**kw) -> ProductState:
    # one 4-roll pack every 14 days → 4/14 rolls a day
    fields = dict(name="Toilet paper 4r", cadence="biweekly", median_interval_days=14,
                  last_bought=date(2026, 12, 4), runs_out_on=date(2026, 12, 18),
                  units_per_day=1 / 14, content="4r")
    return state(1, **(fields | kw))


def test_bulk_picks_the_cheapest_pack_that_is_used_up_in_time():
    # Review Focus 4: the 48-roll pack saves more but lasts 168 days > 120.
    packs = [variant("24r", 1399), variant("48r", 2599), variant("4r", 299)]
    [a] = run([toilet_paper()], {1: price(1, 299)}, {1: packs})
    assert (a.kind, a.saving_cents) == ("bulk", 395)   # (74.75 − 58.29) × 24 = 299×6 − 1399
    assert a.reason == "24r at €0,58/pc vs €0,75/pc (−22%); used up in ~84 days"
    assert a.detail["technical_article_no"] == "T-24r"
    assert a.detail["days_to_use"] == 84


@pytest.mark.parametrize("perishable", [True, None])
def test_no_bulk_for_perishable_or_unknown_perishability(perishable):
    milk = state(1, is_perishable=perishable, content="1L", units_per_day=12 / 14,
                 cadence="biweekly", median_interval_days=14)
    assert run([milk], {1: price(1, 109)}, {1: [variant("6x1L", 540)]}) == []


@pytest.mark.parametrize(("frozen", "expected"), [(True, []), (False, [500]), (None, [500])])
def test_frozen_shelf_life_is_90_days(frozen, expected):
    fries = state(1, is_frozen=frozen, content="1kg", units_per_day=0.1)   # 10kg lasts 100 days
    result = run([fries], {1: price(1, 349)}, {1: [variant("10kg", 2990)]})
    assert [a.saving_cents for a in result] == expected


def test_bulk_needs_5_percent_lower_unit_price():
    oil = state(1, content="1L", units_per_day=0.05)
    assert [a.saving_cents for a in run([oil], {1: price(1, 150)}, {1: [variant("2L", 285)]})] == [15]
    assert run([oil], {1: price(1, 150)}, {1: [variant("2L", 290)]}) == []


def test_bulk_compares_like_units_only_and_only_bigger_packs():
    oil = state(1, content="1L", units_per_day=0.05)
    others = [variant("12pc", 100), variant("500ml", 50), variant(None, 10)]
    assert run([oil], {1: price(1, 150)}, {1: others}) == []


def test_bulk_variant_size_falls_back_to_unit_size_and_unit():
    oil = state(1, content="1L", units_per_day=0.05)
    pack = variant("big pack", 285, unit_size=2.0, unit="l")
    assert [a.saving_cents for a in run([oil], {1: price(1, 150)}, {1: [pack]})] == [15]


def test_bulk_for_weighed_product_uses_kg_per_day():
    nuts = state(1, is_weighed=True, content=None, units_per_day=0.02, typical_qty=0.3)
    [a] = run([nuts], {1: price(1, 1290)}, {1: [variant("1kg", 990)]})   # 50 days
    assert (a.kind, a.saving_cents) == ("bulk", 300)
    assert a.reason == "1kg at €9,90/kg vs €12,90/kg (−23%); used up in ~50 days"


def test_no_bulk_without_regular_cadence_usage_or_known_content():
    packs = {1: [variant("24r", 1399)]}
    assert run([toilet_paper(cadence="irregular")], {1: price(1, 299)}, packs) == []
    assert run([replace(toilet_paper(), units_per_day=None)], {1: price(1, 299)}, packs) == []
    assert run([replace(toilet_paper(), content="a pack")], {1: price(1, 299)}, packs) == []
    assert run([toilet_paper()], {1: price(1, None)}, packs) == []


# --- ordering ----------------------------------------------------------------------------------

def test_advice_is_grouped_by_kind_then_biggest_saving_first():
    states = [state(1, typical_qty=1), state(2, typical_qty=5), replace(toilet_paper(), product_id=4),
              state(3, runs_out_on=date(2026, 12, 20))]
    prices = {1: price(1, 229, ago=250), 2: price(2, 229, ago=250), 3: price(3, 275, ago=250), 4: price(4, 299)}
    result = run(states, prices, {4: [variant("24r", 1399)]})
    assert [(a.kind, a.product_id) for a in result] == [("buy_now", 2), ("buy_now", 1), ("delay", 3), ("bulk", 4)]
