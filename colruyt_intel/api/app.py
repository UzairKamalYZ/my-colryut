"""FastAPI application: JSON API under /api, health check, and the built React app."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from colruyt_intel.api import routes_crawler, routes_insights, routes_mappings, routes_products, routes_receipts
from colruyt_intel.db.schema import connect, init_db
from colruyt_intel.ingest.importer import read_with_ocr
from colruyt_intel.ingest.pdf_text import extract_pages
from colruyt_intel.settings import ROOT, Settings

CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "colruyt-intel"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def _default_source_factory(settings: Settings) -> Any:
    from colruyt_intel.pricing.colruyt_api import ColruytApiSource
    return ColruytApiSource(settings.place_id, lang=settings.lang)


def create_app(
    settings: Settings,
    *,
    crawler: Any | None = None,
    source_factory: Callable[[Settings], Any] | None = None,
    extractor: Callable[[Path], list[str]] = extract_pages,
    ocr_reader: Callable[[Path, Any], Any] = read_with_ocr,
    web_dist: Path | None = None,
    today: Callable[[], date] | None = None,
) -> FastAPI:
    conn = connect(settings.db_file)
    try:
        init_db(conn)
    finally:
        conn.close()

    app = FastAPI(title="Colruyt Intel", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.settings = settings
    app.state.crawler = crawler
    app.state.source_factory = source_factory or _default_source_factory
    app.state.extractor = extractor
    app.state.ocr_reader = ocr_reader
    app.state.today = today or (lambda: datetime.now(ZoneInfo(settings.timezone)).date())

    @app.middleware("http")
    async def csrf(request: Request, call_next):
        if request.method in UNSAFE and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            return JSONResponse({"detail": "missing X-Requested-With header"}, status_code=403)
        return await call_next(request)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    app.include_router(routes_receipts.router)
    app.include_router(routes_mappings.router)
    app.include_router(routes_products.router)
    app.include_router(routes_insights.router)
    app.include_router(routes_crawler.router)

    _mount_web(app, web_dist or ROOT / "web" / "dist")
    return app


def _mount_web(app: FastAPI, dist: Path) -> None:
    index = dist / "index.html"
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/") or path == "api":
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return JSONResponse({"detail": "UI not built (run: cd web && bun run build)"}, status_code=404)
