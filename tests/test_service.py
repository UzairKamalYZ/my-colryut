import time as _time
from datetime import datetime, timedelta, timezone

import pytest

from colruyt_intel.db.schema import connect, init_db
from colruyt_intel.scheduling.service import CrawlerService
from colruyt_intel.settings import Settings
from tests.seed import add_product
from tests.test_crawler import StubSource, prod

UTC = timezone.utc


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class ClosingStub(StubSource):
    closed = 0

    def close(self):
        ClosingStub.closed += 1


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", db_file=tmp_path / "data" / "colruyt.db", place_id=474,
                    run_at=("03:00",), timezone="Europe/Brussels", snapshot_retention_days=21, port=8097,
                    log_dir=tmp_path / "logs", lang="nl")


@pytest.fixture
def db(settings):
    conn = connect(settings.db_file)
    init_db(conn)
    add_product(conn, 26168, tech="26168")
    yield conn
    conn.close()


def _service(settings, now, **kw):
    clock = Clock(now)
    svc = CrawlerService(settings, lambda s: ClosingStub([prod("26168", 149)]), clock=clock, **kw)
    return svc, clock


def _runs(db):
    return [tuple(r) for r in db.execute("select started_at, trigger, status from crawl_runs order by id")]


def _add_run(db, started_at):
    with db:
        db.execute("insert into crawl_runs (started_at, status) values (?, 'ok')", (started_at,))


def test_first_start_catches_up_at_once(settings, db):
    svc, _ = _service(settings, datetime(2026, 12, 8, 12, 0, tzinfo=UTC))
    report = svc.tick()
    assert report is not None and report.status == "ok"
    assert _runs(db) == [("2026-12-08T12:00:00+00:00", "schedule", "ok")]


def test_catch_up_after_missed_slot(settings, db):
    _add_run(db, "2026-12-07T02:00:00+00:00")                     # yesterday's 03:00 ran
    svc, _ = _service(settings, datetime(2026, 12, 8, 9, 0, tzinfo=UTC))   # down over today's 03:00
    assert svc.tick() is not None
    assert len(_runs(db)) == 2


def test_waits_for_next_slot_when_up_to_date(settings, db):
    _add_run(db, "2026-12-08T02:00:01+00:00")
    svc, clock = _service(settings, datetime(2026, 12, 8, 9, 0, tzinfo=UTC))
    assert svc.tick() is None
    assert svc.status()["next_run_at"] == "2026-12-09T02:00:00+00:00"
    clock.now = datetime(2026, 12, 9, 1, 59, 59, tzinfo=UTC)
    assert svc.tick() is None
    clock.now = datetime(2026, 12, 9, 2, 0, 0, tzinfo=UTC)
    assert svc.tick() is not None
    assert _runs(db)[-1][:2] == ("2026-12-09T02:00:00+00:00", "schedule")
    assert svc.status()["next_run_at"] == "2026-12-10T02:00:00+00:00"
    assert svc.tick() is None


def test_run_now_refused_within_15_minutes(settings, db):
    _add_run(db, "2026-12-08T09:00:00+00:00")
    svc, clock = _service(settings, datetime(2026, 12, 8, 9, 14, 59, tzinfo=UTC))
    assert svc.request_run_now() is False
    assert not (settings.data_dir / "run-now").exists()
    clock.now = datetime(2026, 12, 8, 9, 15, tzinfo=UTC)
    assert svc.request_run_now() is True
    assert (settings.data_dir / "run-now").exists()
    assert svc.status()["run_now_pending"] is True

    report = svc.tick()
    assert report is not None
    assert _runs(db)[-1][1] == "request"
    assert not (settings.data_dir / "run-now").exists()
    assert svc.status()["run_now_pending"] is False
    assert svc.request_run_now() is False                          # that run just started


def test_request_file_within_cooldown_is_consumed_and_ignored(settings, db):
    _add_run(db, "2026-12-08T09:00:00+00:00")
    svc, _ = _service(settings, datetime(2026, 12, 8, 9, 5, tzinfo=UTC))
    svc.tick()                                                     # schedule computed: not due
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "run-now").touch()                        # e.g. written by my-stats
    assert svc.tick() is None
    assert not (settings.data_dir / "run-now").exists()
    assert len(_runs(db)) == 1


def test_source_is_closed_after_each_run(settings, db):
    ClosingStub.closed = 0
    svc, _ = _service(settings, datetime(2026, 12, 8, 12, 0, tzinfo=UTC))
    svc.run_once("once")
    assert ClosingStub.closed == 1


def test_status_shape(settings, db):
    _add_run(db, "2026-12-08T02:00:01+00:00")
    svc, _ = _service(settings, datetime(2026, 12, 8, 9, 0, tzinfo=UTC))
    assert svc.status() == {"running": False, "next_run_at": "2026-12-09T02:00:00+00:00",
                            "run_now_pending": False, "last_started_at": "2026-12-08T02:00:01+00:00"}


def test_bad_run_at_fails_at_construction(settings):
    from dataclasses import replace
    with pytest.raises(ValueError):
        CrawlerService(replace(settings, run_at=("25:00",)), lambda s: None)


def test_failing_run_does_not_kill_the_loop(settings, db):
    calls = []

    def factory(s):
        calls.append(1)
        raise RuntimeError("no source")

    svc = CrawlerService(settings, factory, clock=Clock(datetime(2026, 12, 8, 12, 0, tzinfo=UTC)))
    assert svc.tick() is None
    assert calls == [1]
    assert svc.tick() is None                                      # next slot is tomorrow: no retry storm
    assert calls == [1]


def test_thread_starts_runs_and_stops(settings, db):
    svc = CrawlerService(settings, lambda s: ClosingStub([prod("26168", 149)]), tick_seconds=0.01)
    svc.start()
    try:
        deadline = _time.monotonic() + 5
        while not _runs(db) and _time.monotonic() < deadline:
            _time.sleep(0.01)
    finally:
        svc.stop()
    assert len(_runs(db)) == 1
    assert not svc.is_alive()


def test_custom_job_runs_instead_of_plain_crawl(settings, db):
    calls = []

    def job(conn, source, *, place_id, now, trigger, snapshot_days, tz):
        calls.append((place_id, trigger, snapshot_days, tz))
        from colruyt_intel.pricing.crawler import run_crawl
        return run_crawl(conn, source, place_id=place_id, now=now, trigger=trigger)

    svc, _ = _service(settings, datetime(2026, 12, 9, 2, 0, tzinfo=UTC), job=job)
    report = svc.run_once("request")
    assert calls == [(474, "request", 21, "Europe/Brussels")]
    assert report.status == "ok"


def test_a_run_interrupted_by_a_restart_is_closed_and_caught_up(settings, db):
    with db:
        db.execute("insert into crawl_runs (started_at, status) values ('2026-12-09T02:00:05+00:00', 'running')")
    svc, clock = _service(settings, datetime(2026, 12, 9, 2, 10, tzinfo=UTC))   # 03:10 Brussels, after the slot
    svc.close_interrupted_runs()
    row = db.execute("select status, error, finished_at from crawl_runs order by id limit 1").fetchone()
    assert row[0] == "failed" and "interrupted" in row[1] and row[2] is not None
    assert svc.tick() is not None          # the missed night runs again now
