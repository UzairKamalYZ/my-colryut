"""The crawler service: a daemon thread that runs the nightly crawl at COLRUYT_RUN_AT.

Ported from uk-agents' property_crawler/main.py CrawlerService:
- a missed slot (restart, deploy, suspended machine) is caught up as soon as the service runs;
- a "run now" request is a file (data_dir/run-now) that the web app (or my-stats) writes; the loop
  consumes it, and ignores it when the last run started less than 15 minutes ago;
- the loop ticks every second and compares with the clock, so stop() and requests are noticed quickly.
Each run opens its own DB connection and price source, and closes both afterwards.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

from colruyt_intel.db.schema import connect, init_db
from colruyt_intel.pricing.crawler import CrawlReport, CrawlSource, run_crawl
from colruyt_intel.scheduling.schedule import missed_run, next_run, parse_run_at
from colruyt_intel.settings import Settings

log = logging.getLogger(__name__)

REQUEST_COOLDOWN = timedelta(minutes=15)
REQUEST_FILE = "run-now"


INTERRUPTED = "interrupted (app restarted during the run)"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CrawlerService:
    def __init__(self, settings: Settings, source_factory: Callable[[Settings], CrawlSource], *,
                 clock: Callable[[], datetime] = _utcnow, tick_seconds: float = 1.0,
                 job: Callable[..., CrawlReport] | None = None) -> None:
        parse_run_at(settings.run_at)          # fail at start-up on a bad COLRUYT_RUN_AT
        next_run(clock(), settings.run_at, settings.timezone)   # ... or a bad COLRUYT_TIMEZONE
        self.settings = settings
        self._source_factory = source_factory
        self._job = job or run_crawl   # same keyword interface as run_crawl
        self._clock = clock
        self._tick_seconds = tick_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()          # one run at a time (scheduled vs. direct run_once)
        self._running = False
        self._due: datetime | None = None

    @property
    def request_file(self):
        return self.settings.data_dir / REQUEST_FILE

    # -- lifecycle ----------------------------------------------------------------------

    def start(self) -> None:
        if self.is_alive():
            return
        self.close_interrupted_runs()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="crawler", daemon=True)
        self._thread.start()
        log.info("Crawler service started: runs at %s (%s)", ", ".join(self.settings.run_at), self.settings.timezone)

    def stop(self, timeout: float | None = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
        log.info("Crawler service stopped")

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def __enter__(self) -> CrawlerService:
        self.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()

    # -- runs ---------------------------------------------------------------------------

    def run_once(self, trigger: str = "once") -> CrawlReport:
        with self._lock:
            self._running = True
            try:
                conn = connect(self.settings.db_file)
                try:
                    init_db(conn)
                    source = self._source_factory(self.settings)
                    try:
                        return self._job(conn, source, place_id=self.settings.place_id, now=self._clock(),
                                         trigger=trigger, snapshot_days=self.settings.snapshot_retention_days,
                                         tz=self.settings.timezone)
                    finally:
                        close = getattr(source, "close", None)
                        if close is not None:
                            close()
                finally:
                    conn.close()
            finally:
                self._running = False

    def tick(self) -> CrawlReport | None:
        """One loop step: run when a request is taken or the slot is due. Returns the report of a run."""
        now = self._clock()
        if self._due is None:
            self._due = self._compute_due(now)
        if self._take_request(now):
            trigger = "request"
        elif now >= self._due:
            trigger = "schedule"
        else:
            return None
        try:
            return self.run_once(trigger)
        except Exception:
            log.exception("Crawl run (%s) failed", trigger)
            return None
        finally:
            # whatever happened, wait for the next slot (no retry storm after a failure)
            self._due = next_run(self._clock(), self.settings.run_at, self.settings.timezone)
            log.info("Next crawl at %s UTC", self._due.isoformat(timespec="seconds"))

    def request_run_now(self) -> bool:
        """Ask the loop for a run now. False within the cooldown after the last run started, or while running."""
        last = self.last_started()
        if self._running or (last is not None and self._clock() - last < REQUEST_COOLDOWN):
            return False
        self.request_file.parent.mkdir(parents=True, exist_ok=True)
        self.request_file.touch()
        log.info("Crawl requested")
        return True

    def status(self) -> dict:
        last = self.last_started()
        due = self._due or self._compute_due(self._clock())
        return {
            "running": self._running,
            "next_run_at": due.isoformat(timespec="seconds"),
            "run_now_pending": self.request_file.exists(),
            "last_started_at": last.isoformat(timespec="seconds") if last else None,
        }

    def close_interrupted_runs(self) -> int:
        """Runs still 'running' at start-up were cut off by a restart: close them so my-stats doesn't show them
        as running forever, and don't count them as started so the missed night is caught up."""
        conn = connect(self.settings.db_file)
        try:
            init_db(conn)
            with conn:
                n = conn.execute(
                    "update crawl_runs set status = 'failed', error = ?, finished_at = ? where status = 'running'",
                    (INTERRUPTED, self._clock().isoformat(timespec="seconds"))).rowcount
        finally:
            conn.close()
        if n:
            log.warning("Closed %d crawl run(s) interrupted by a restart", n)
        return n

    def last_started(self) -> datetime | None:
        if not self.settings.db_file.exists():
            return None
        conn = connect(self.settings.db_file)
        try:
            init_db(conn)
            row = conn.execute("select max(started_at) from crawl_runs where coalesce(error, '') != ?",
                               (INTERRUPTED,)).fetchone()
        finally:
            conn.close()
        return datetime.fromisoformat(row[0]) if row and row[0] else None

    # -- internals ----------------------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("Crawler loop error")
            self._stop.wait(self._tick_seconds)

    def _compute_due(self, now: datetime) -> datetime:
        s = self.settings
        if missed_run(self.last_started(), now, s.run_at, s.timezone):
            return now                         # never ran, or a slot was missed: catch up
        return next_run(now, s.run_at, s.timezone)

    def _take_request(self, now: datetime) -> bool:
        try:
            self.request_file.unlink()
        except FileNotFoundError:
            return False
        except OSError:
            log.exception("Could not remove the run request %s; ignored", self.request_file)
            return False
        last = self.last_started()
        if last is not None and now - last < REQUEST_COOLDOWN:
            log.info("Run request ignored: the last run started at %s, less than 15 min ago",
                     last.isoformat(timespec="seconds"))
            return False
        log.info("Run requested; starting a crawl now")
        return True
