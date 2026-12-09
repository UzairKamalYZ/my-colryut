import os

from colruyt_intel.settings import Settings


def test_defaults_without_env(monkeypatch, tmp_path):
    for key in list(os.environ):
        if key.startswith("COLRUYT_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("COLRUYT_DATA_DIR", str(tmp_path))
    s = Settings.from_env(load_env_file=False)
    assert s.db_file == tmp_path / "colruyt.db"
    assert s.receipts_dir == tmp_path / "receipts"
    assert (s.place_id, s.port, s.snapshot_retention_days, s.timezone) == (474, 8097, 21, "Europe/Brussels")
    assert s.run_at == ("03:00",)
    assert s.lang == "fr"


def test_env_overrides(monkeypatch, tmp_path):
    monkeypatch.setenv("COLRUYT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("COLRUYT_DB_FILE", str(tmp_path / "x.db"))
    monkeypatch.setenv("COLRUYT_RUN_AT", "02:30, 14:00")
    monkeypatch.setenv("COLRUYT_PLACE_ID", "4076")
    s = Settings.from_env(load_env_file=False)
    assert s.db_file == tmp_path / "x.db"
    assert s.run_at == ("02:30", "14:00")
    assert s.place_id == 4076


def test_host_defaults_to_localhost(monkeypatch, tmp_path):
    monkeypatch.delenv("COLRUYT_HOST", raising=False)
    monkeypatch.setenv("COLRUYT_DATA_DIR", str(tmp_path))
    assert Settings.from_env(load_env_file=False).host == "127.0.0.1"
    monkeypatch.setenv("COLRUYT_HOST", "172.17.0.1")
    assert Settings.from_env(load_env_file=False).host == "172.17.0.1"
