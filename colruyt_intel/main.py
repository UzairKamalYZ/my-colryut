"""The app: API + React UI + nightly scheduler in one process.

    uv run python -m colruyt_intel.main      (listens on COLRUYT_HOST:COLRUYT_PORT, default 127.0.0.1:8097)
"""
from __future__ import annotations

import logging
from functools import partial

import uvicorn
from fastapi import FastAPI

from colruyt_intel.api.app import create_app
from colruyt_intel.logging_setup import setup_logging
from colruyt_intel.nightly import nightly_job
from colruyt_intel.pricing.colruyt_api import ColruytApiSource
from colruyt_intel.scheduling.service import CrawlerService
from colruyt_intel.settings import Settings

log = logging.getLogger("colruyt_intel.main")


def _source(settings: Settings) -> ColruytApiSource:
    return ColruytApiSource(settings.place_id, lang=settings.lang)


def build(*, load_env_file: bool = True) -> tuple[FastAPI, CrawlerService]:
    settings = Settings.from_env(load_env_file=load_env_file)
    setup_logging(settings.log_dir)
    service = CrawlerService(settings, _source, job=partial(nightly_job, backup_dir=settings.data_dir / "backups"))
    app = create_app(settings, crawler=service, source_factory=_source)
    return app, service


def run() -> None:
    app, service = build()
    settings = app.state.settings
    service.start()
    try:
        log.info("Colruyt Intel on http://%s:%s (data: %s)", settings.host, settings.port, settings.data_dir)
        uvicorn.run(app, host=settings.host, port=settings.port, log_config=None)
    finally:
        service.stop()


if __name__ == "__main__":
    run()
