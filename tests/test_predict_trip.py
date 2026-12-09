from datetime import date, timedelta

from colruyt_intel.predict.trip import next_trip
from colruyt_intel.predict.types import NextTrip, Trip

TODAY = date(2026, 12, 8)  # Tuesday
LAST_FRIDAY = date(2026, 12, 4)


def trip(day: date, trip_type: str = "big_weekly", paid_cents: int = 10_000) -> Trip:
    return Trip(day=day, weekday=day.weekday(), trip_type=trip_type, paid_cents=paid_cents)


def eight_friday_trips() -> list[Trip]:
    return [trip(LAST_FRIDAY - timedelta(weeks=w)) for w in range(7, -1, -1)]


def test_next_trip_is_the_next_friday_after_the_last_trip():
    trips = [trip(date(2026, 10, 6), "top_up"), *eight_friday_trips(), trip(date(2026, 11, 24), "top_up")]
    assert next_trip(trips, TODAY) == NextTrip(
        day=date(2026, 12, 11),
        trip_type="big_weekly",
        reason="You shop on Fridays (8 of the last 8 big trips)",
    )


def test_next_trip_can_be_today_when_no_trip_yet_today():
    assert next_trip(eight_friday_trips(), date(2026, 12, 11)).day == date(2026, 12, 11)


def test_next_trip_skips_today_when_already_shopped_today():
    trips = [*eight_friday_trips(), trip(date(2026, 12, 11))]
    assert next_trip(trips, date(2026, 12, 11)).day == date(2026, 12, 18)


def test_only_big_trips_of_the_last_8_weeks_pick_the_weekday():
    # Old Saturday habit (> 8 weeks ago) and recent Monday top-ups don't count.
    old = [trip(date(2026, 9, 5) + timedelta(weeks=w)) for w in range(5)]  # Saturdays, last 3 Oct
    recent_fridays = [trip(date(2026, 11, 20)), trip(date(2026, 11, 27))]
    top_ups = [trip(date(2026, 11, 23), "top_up"), trip(date(2026, 11, 30), "top_up"),
               trip(date(2026, 12, 7), "top_up")]
    result = next_trip([*old, *recent_fridays, *top_ups], TODAY)
    assert result.day == date(2026, 12, 11)
    assert result.reason == "You shop on Fridays (2 of the last 2 big trips)"


def test_falls_back_to_all_trips_when_no_big_trip_in_8_weeks():
    trips = [trip(date(2026, 11, 16), "top_up"), trip(date(2026, 11, 23), "top_up"),
             trip(date(2026, 11, 27), "top_up")]
    result = next_trip(trips, TODAY)
    assert result == NextTrip(
        day=date(2026, 12, 14), trip_type="top_up",
        reason="You shop on Mondays (2 of the last 3 trips)",
    )


def test_trip_type_is_most_common_among_last_4_trips_on_that_weekday():
    fridays = [LAST_FRIDAY - timedelta(weeks=w) for w in range(5, -1, -1)]
    types = ["big_weekly", "big_weekly", "biweekly", "big_weekly", "biweekly", "biweekly"]
    trips = [trip(d, t) for d, t in zip(fridays, types)]
    assert next_trip(trips, TODAY).trip_type == "biweekly"


def test_weekday_tie_goes_to_the_most_recent_trip():
    trips = [trip(date(2026, 11, 26)), trip(date(2026, 11, 27))]  # Thursday, Friday
    assert next_trip(trips, TODAY).day == date(2026, 12, 11)


def test_no_trips_at_all_gives_today():
    assert next_trip([], TODAY) == NextTrip(day=TODAY, trip_type="big_weekly", reason="No trips yet")
