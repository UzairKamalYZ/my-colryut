from datetime import datetime

from colruyt_intel.ingest.summary import median_gap_days


def test_gap_counts_calendar_days_not_elapsed_hours():
    # Friday 09:56 → next Friday 09:17 is a 7-day gap, even though < 7×24 h elapsed
    assert median_gap_days([datetime(2026, 6, 12, 9, 56), datetime(2026, 6, 19, 9, 17)]) == 7


def test_gap_is_none_for_a_single_trip():
    assert median_gap_days([datetime(2026, 6, 12, 9, 56)]) is None
