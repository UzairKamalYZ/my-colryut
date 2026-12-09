from dataclasses import replace
from datetime import date

from colruyt_intel.predict.basket import predict_basket
from colruyt_intel.predict.types import BasketItem, CurrentPrice, NextTrip, ProductState

TODAY = date(2026, 12, 8)  # Tuesday
NXT = NextTrip(day=date(2026, 12, 11), trip_type="big_weekly", reason="You shop on Fridays")


def state(product_id: int = 1, **kw) -> ProductState:
    base = ProductState(
        product_id=product_id, article_no=1000 + product_id, name=f"Product {product_id}",
        is_weighed=False, is_perishable=True, is_frozen=False, cadence="weekly", trips=10,
        median_interval_days=7, iqr_days=1, typical_qty=1, units_per_day=1 / 7,
        last_bought=date(2026, 12, 4), runs_out_on=date(2026, 12, 11), content=None,
    )
    return replace(base, **kw)


def price(product_id: int, price_cents: int | None, source: str = "crawl", **kw) -> CurrentPrice:
    base = CurrentPrice(
        product_id=product_id, price_cents=price_cents, unit_price_cents=None, unit=None,
        promo_active=False, promo_text=None, promo_end=None, source=source, as_of=TODAY,
        price_14d_ago_cents=None,
    )
    return replace(base, **kw)


def ids(basket) -> list[int]:
    return [i.product_id for i in basket.items]


def test_milk_due_on_trip_day_is_in_basket_with_cost():
    milk = state(1, name="Milk 1L", cadence="biweekly", median_interval_days=14, typical_qty=12,
                 last_bought=date(2026, 11, 27), runs_out_on=date(2026, 12, 11))
    basket = predict_basket([milk], {1: price(1, 109)}, NXT, TODAY)
    assert basket.items == [BasketItem(
        product_id=1, name="Milk 1L", qty=12, unit="pc", unit_price_cents=109, cost_cents=1308,
        price_source="crawl", reason="biweekly, last bought 27/11, runs out 11/12",
    )]
    assert basket.total_cents == 1308


def test_weighed_bananas_use_kg_and_price_per_kg_from_receipt():
    bananas = state(2, name="Bananas", is_weighed=True, typical_qty=1.234)
    basket = predict_basket([bananas], {2: price(2, 199, source="receipt")}, NXT, TODAY)
    item = basket.items[0]
    assert (item.qty, item.unit, item.unit_price_cents, item.cost_cents, item.price_source) == (
        1.234, "kg", 199, 246, "receipt")  # 1.234 × 199 = 245.566 → 246
    assert basket.total_cents == 246


def test_lapsed_product_is_not_in_basket():
    # Review Focus 3: bought on many trips, last on 18/09 = 81 days ago > 2.5 × 7.
    lapsed = state(3, trips=6, last_bought=date(2026, 9, 18), runs_out_on=date(2026, 9, 25))
    assert predict_basket([lapsed], {3: price(3, 250)}, NXT, TODAY).items == []


def test_lapse_boundary_is_two_and_a_half_median_gaps():
    on_edge = state(4, last_bought=date(2026, 11, 21), runs_out_on=date(2026, 11, 28))  # 17 d ≤ 17.5
    past_edge = state(5, last_bought=date(2026, 11, 20), runs_out_on=date(2026, 11, 27))  # 18 d
    assert ids(predict_basket([on_edge, past_edge], {}, NXT, TODAY)) == [4]


def test_only_weekly_biweekly_and_monthly_products_are_predicted():
    states = [state(10, cadence="weekly"), state(11, cadence="biweekly"), state(12, cadence="monthly"),
              state(13, cadence="irregular"), state(14, cadence="one-off")]
    assert ids(predict_basket(states, {}, NXT, TODAY)) == [10, 11, 12]


def test_due_when_runs_out_within_six_days_after_trip():
    monthly = dict(cadence="monthly", median_interval_days=30, last_bought=date(2026, 11, 20))
    in_window = state(20, runs_out_on=date(2026, 12, 17), **monthly)
    too_late = state(21, runs_out_on=date(2026, 12, 18), **monthly)
    assert ids(predict_basket([in_window, too_late], {}, NXT, TODAY)) == [20]


def test_due_when_last_bought_plus_median_within_three_days_after_trip():
    monthly = dict(cadence="monthly", median_interval_days=30, runs_out_on=None)
    in_window = state(30, last_bought=date(2026, 11, 14), **monthly)   # +30 = 14/12
    too_late = state(31, last_bought=date(2026, 11, 15), **monthly)    # +30 = 15/12
    basket = predict_basket([in_window, too_late], {}, NXT, TODAY)
    assert ids(basket) == [30]
    assert basket.items[0].reason == "monthly, last bought 14/11, usually every 30 days"


def test_item_without_price_is_listed_without_cost():
    basket = predict_basket([state(40), state(41)], {41: price(41, 250), 40: price(40, None)}, NXT, TODAY)
    no_price, priced = basket.items
    assert (no_price.unit_price_cents, no_price.cost_cents, no_price.price_source) == (None, None, "none")
    assert (priced.cost_cents, basket.total_cents) == (250, 250)


def test_missing_typical_qty_counts_as_one():
    basket = predict_basket([state(50, typical_qty=None)], {50: price(50, 199)}, NXT, TODAY)
    assert (basket.items[0].qty, basket.total_cents) == (1, 199)


def test_items_are_sorted_by_name():
    states = [state(60, name="Yoghurt"), state(61, name="apples"), state(62, name="Bread")]
    assert [i.name for i in predict_basket(states, {}, NXT, TODAY).items] == ["apples", "Bread", "Yoghurt"]


def test_products_seen_on_fewer_than_4_trips_are_left_out():
    # backtest on the real receipts: requiring 4+ trips cut the mean error from €23 to €15
    basket = predict_basket([state(1, trips=3), state(2, trips=4)], {}, NXT, TODAY)
    assert ids(basket) == [2]


def test_piece_quantities_are_whole_numbers():
    basket = predict_basket([state(1, typical_qty=1.5), state(2, typical_qty=0.4)], {1: price(1, 100), 2: price(2, 100)},
                            NXT, TODAY)
    assert [(i.qty, i.cost_cents) for i in basket.items] == [(2, 200), (1, 100)]


def test_weighed_quantities_keep_their_decimals():
    basket = predict_basket([state(1, is_weighed=True, typical_qty=1.394)], {1: price(1, 163)}, NXT, TODAY)
    assert basket.items[0].qty == 1.394
