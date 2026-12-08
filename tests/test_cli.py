import pytest

from colruyt_intel import cli
from tests.conftest import fixture_pages

FILES = {"a.pdf": "receipt_big_2pages.txt", "b.PDF": "receipt_topup_vouchers.txt"}


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "in"
    d.mkdir()
    for i, name in enumerate(FILES):
        (d / name).write_bytes(f"%PDF-{i}".encode())
    (d / "notes.txt").write_text("not a pdf")
    return d


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("COLRUYT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("COLRUYT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(cli, "extract_pages", lambda path: fixture_pages(FILES[path.name]))

    def _run(*argv):
        code = cli.main(list(argv))
        return code, capsys.readouterr().out
    return _run


def test_cli_imports_folder_and_prints_summary(run, folder):
    code, out = run("import", str(folder))
    assert code == 0
    assert "imported: 2" in out
    assert "12/06/2026 → 23/06/2026" in out
    assert "CADI WOLUWE-ST-P" in out and "CADI ROODEBEEK" in out
    assert "€ 62,67" in out  # 53,89 + 8,78
    assert "distinct articles: 10" in out


def test_cli_second_run_reports_duplicates(run, folder):
    run("import", str(folder))
    code, out = run("import", str(folder))
    assert code == 0
    assert "imported: 0" in out and "duplicate: 2" in out


def test_cli_lists_failures_and_keeps_going(run, folder, monkeypatch):
    def flaky(path):
        if path.name == "a.pdf":
            raise cli.NoTextLayer("a.pdf: no text layer")
        return fixture_pages(FILES[path.name])
    monkeypatch.setattr(cli, "extract_pages", flaky)
    code, out = run("import", str(folder))
    assert code == 0
    assert "imported: 1" in out and "failed: 1" in out
    assert "a.pdf: a.pdf: no text layer" in out


def test_cli_missing_dir_exits_2(run, tmp_path):
    code, _ = run("import", str(tmp_path / "nope"))
    assert code == 2


def test_eur_format_is_belgian():
    assert cli.eur(193709) == "€ 1.937,09"
    assert cli.eur(-516) == "-€ 5,16"


def test_db_override_keeps_pdfs_next_to_that_db(run, folder, tmp_path):
    db = tmp_path / "trial" / "x.db"
    code, _ = run("import", str(folder), "--db", str(db))
    assert code == 0
    assert len(list((db.parent / "receipts").glob("*.pdf"))) == 2
    assert not (tmp_path / "data" / "receipts").exists()
