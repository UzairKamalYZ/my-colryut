from fastapi.testclient import TestClient

from colruyt_intel.main import build
from colruyt_intel.scheduling.service import CrawlerService


def test_build_wires_app_and_crawler_service(tmp_path, monkeypatch):
    monkeypatch.setenv("COLRUYT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("COLRUYT_LOG_DIR", str(tmp_path / "logs"))
    app, service = build(load_env_file=False)
    assert isinstance(service, CrawlerService)
    assert app.state.crawler is service
    assert not service.is_alive()          # build doesn't start threads; run() does
    assert TestClient(app).get("/healthz").json() == {"ok": True}
