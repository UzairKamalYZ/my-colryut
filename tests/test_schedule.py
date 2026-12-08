from datetime import datetime, time, timezone

import pytest

from colruyt_intel.scheduling.schedule import missed_run, next_run, parse_run_at, previous_slot

UTC = timezone.utc
BXL = "Europe/Brussels"


def test_parse_run_at_sorts_and_dedupes():
    assert parse_run_at(("13:00", "03:00", "3:00")) == [time(3, 0), time(13, 0)]


@pytest.mark.parametrize("bad", [(), ("25:00",), ("3h",), ("",)])
def test_parse_run_at_rejects_bad_values(bad):
    with pytest.raises(ValueError):
        parse_run_at(bad)


def test_unknown_timezone_is_rejected():
    with pytest.raises(ValueError, match="time zone"):
        next_run(datetime(2026, 12, 8, tzinfo=UTC), ("03:00",), "Mars/Olympus")


def test_next_run_later_today_in_winter():
    # 01:00 UTC = 02:00 CET; 03:00 CET = 02:00 UTC the same day
    assert next_run(datetime(2026, 12, 8, 1, 0, tzinfo=UTC), ("03:00",), BXL) == \
        datetime(2026, 12, 8, 2, 0, tzinfo=UTC)


def test_next_run_already_past_today_moves_to_tomorrow():
    assert next_run(datetime(2026, 12, 8, 12, 0, tzinfo=UTC), ("03:00",), BXL) == \
        datetime(2026, 12, 9, 2, 0, tzinfo=UTC)


def test_next_run_exactly_at_slot_is_the_next_slot():
    assert next_run(datetime(2026, 12, 8, 2, 0, tzinfo=UTC), ("03:00", "13:00"), BXL) == \
        datetime(2026, 12, 8, 12, 0, tzinfo=UTC)


def test_next_run_across_spring_dst_change():
    # Sunday 29 March 2026: clocks go 02:00 CET -> 03:00 CEST; 03:00 CEST = 01:00 UTC
    assert next_run(datetime(2026, 3, 28, 12, 0, tzinfo=UTC), ("03:00",), BXL) == \
        datetime(2026, 3, 29, 1, 0, tzinfo=UTC)


def test_next_run_across_autumn_dst_change():
    # Sunday 25 October 2026: back to CET; 03:00 CET = 02:00 UTC
    assert next_run(datetime(2026, 10, 24, 12, 0, tzinfo=UTC), ("03:00",), BXL) == \
        datetime(2026, 10, 25, 2, 0, tzinfo=UTC)


def test_next_run_returns_utc():
    assert next_run(datetime(2026, 12, 8, 12, 0, tzinfo=UTC), ("03:00",), BXL).tzinfo == UTC


def test_previous_slot():
    assert previous_slot(datetime(2026, 12, 8, 1, 0, tzinfo=UTC), ("03:00",), BXL) == \
        datetime(2026, 12, 7, 2, 0, tzinfo=UTC)


def test_missed_run_when_never_ran():
    assert missed_run(None, datetime(2026, 12, 8, 12, 0, tzinfo=UTC), ("03:00",), BXL)


def test_missed_run_after_restart_past_a_slot():
    last = datetime(2026, 12, 7, 2, 0, 5, tzinfo=UTC)       # ran yesterday
    now = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)            # down over today's 03:00
    assert missed_run(last, now, ("03:00",), BXL)


def test_no_missed_run_when_last_slot_ran():
    last = datetime(2026, 12, 8, 2, 0, 5, tzinfo=UTC)
    now = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)
    assert not missed_run(last, now, ("03:00",), BXL)
