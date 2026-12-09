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
    # no text layer → OCR is tried; the fake file can't be read (why depends on whether
    # tesseract is installed on this machine), so it is listed as failed and the batch goes on
    assert "FAILED a.pdf:" in out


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


def test_import_triggers_pattern_recompute(run, folder, tmp_path):
    run("import", str(folder))
    from colruyt_intel.db.schema import connect
    conn = connect(tmp_path / "data" / "colruyt.db")
    products = conn.execute("select count(*) from products").fetchone()[0]
    patterns = conn.execute("select count(*) from product_patterns").fetchone()[0]
    trips = conn.execute("select count(*) from trips").fetchone()[0]
    assert (products, patterns, trips) == (10, 10, 2)


def test_patterns_command_prints_cadence_table(run, folder):
    run("import", str(folder))
    code, out = run("patterns", "--all")
    assert code == 0
    assert "one-off: 10" in out
    assert "EVERYDAY Lait entier brique 1L" in out


class StubSource:
    name = "colruyt-api"

    def __init__(self, error=None):
        self.error = error

    def fetch_products(self, nos):
        if self.error:
            raise self.error
        return []

    def search_products(self, term):
        return []

    def close(self):
        pass


def test_map_command_prints_report(run, folder, monkeypatch):
    run("import", str(folder))
    monkeypatch.setattr(cli, "make_source", lambda settings: StubSource())
    code, out = run("map")
    assert code == 0
    assert "unmatched: 10" in out


def test_map_command_reports_api_error_without_traceback(run, folder, monkeypatch):
    from colruyt_intel.pricing.colruyt_api import ColruytApiError
    run("import", str(folder))
    monkeypatch.setattr(cli, "make_source", lambda settings: StubSource(ColruytApiError("HTTP 500")))
    code, out = run("map")
    assert code == 1
    assert "HTTP 500" in out


def test_recompute_command(run, folder):
    run("import", str(folder))
    code, out = run("recompute")
    assert code == 0
    assert "10 product patterns" in out


class CrawlStub(StubSource):
    def __init__(self, error=None):
        super().__init__(error)
        self.closed = False

    def fetch_products(self, nos):
        if self.error:
            raise self.error
        return [{"technicalArticleNumber": n, "price": {"basicPrice": 1.49, "measurementUnitPrice": 1.49,
                                                        "measurementUnit": "L"}} for n in nos]

    def close(self):
        self.closed = True


def _map_one(tmp_path):
    from colruyt_intel.db.schema import connect
    conn = connect(tmp_path / "data" / "colruyt.db")
    with conn:
        conn.execute("update products set technical_article_no = '999' where id = (select min(id) from products)")
    return conn


def test_crawl_once_runs_a_crawl(run, folder, monkeypatch, tmp_path):
    run("import", str(folder))
    conn = _map_one(tmp_path)
    stub = CrawlStub()
    monkeypatch.setattr(cli, "make_source", lambda settings: stub)
    code, out = run("crawl", "--once")
    assert code == 0
    assert "status: ok" in out
    assert stub.closed
    assert conn.execute("select trigger from crawl_runs").fetchone()[0] == "once"
    # prices first for what was already mapped (one product); pending ones are mapped afterwards
    assert conn.execute("select count(*) from price_snapshots").fetchone()[0] == 1
    conn.close()


def test_crawl_once_reports_block(run, folder, monkeypatch, tmp_path):
    from colruyt_intel.pricing.source import SourceBlocked
    run("import", str(folder))
    _map_one(tmp_path).close()
    monkeypatch.setattr(cli, "make_source", lambda settings: CrawlStub(SourceBlocked(456)))
    code, out = run("crawl", "--once")
    assert code == 1
    assert "status: stopped" in out and "backing off until" in out


def test_crawl_without_once_explains(run):
    code, _ = run("crawl")
    assert code == 2


def test_purge_command(run, tmp_path):
    from colruyt_intel.db.schema import connect, init_db
    conn = connect(tmp_path / "data" / "colruyt.db")
    init_db(conn)
    with conn:
        conn.execute("insert into price_snapshots (technical_article_no, place_id, crawled_at, crawl_day)"
                     " values ('1', 474, '2020-01-01T00:00:00+00:00', '2020-01-01')")
        conn.execute("insert into crawl_runs (started_at, status) values ('2020-01-01T00:00:00+00:00', 'ok')")
    code, out = run("purge")
    assert code == 0
    assert "snapshots removed: 1" in out and "runs removed: 1" in out
    conn.close()


def test_crawl_once_runs_the_full_nightly_job(run, folder, monkeypatch, tmp_path):
    run("import", str(folder))
    _map_one(tmp_path).close()
    monkeypatch.setattr(cli, "make_source", lambda settings: CrawlStub())
    run("crawl", "--once")
    backups = list((tmp_path / "data" / "backups").glob("colruyt-*.db"))
    assert len(backups) == 1
