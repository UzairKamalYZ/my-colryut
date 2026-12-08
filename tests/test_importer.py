from colruyt_intel.ingest.importer import import_file
from colruyt_intel.ingest.pdf_text import NoTextLayer
from tests.conftest import fixture_pages


def extractor_for(name):
    return lambda path: fixture_pages(name)


def _count(conn, table):
    return conn.execute(f"select count(*) from {table}").fetchone()[0]


def test_import_writes_receipt_and_lines(conn, fake_pdf, tmp_path):
    store = tmp_path / "receipts"
    result = import_file(conn, fake_pdf("a.pdf"), store, extractor=extractor_for("receipt_big_2pages.txt"))
    assert result.status == "imported"
    row = conn.execute("select * from receipts").fetchone()
    assert (row["store_code"], row["paid_cents"], row["status"], row["purchased_at"]) == (
        "3108", 5389, "ok", "2026-06-12T09:56")
    assert _count(conn, "receipt_lines") == 9
    l = conn.execute("select * from receipt_lines where article_no = 29750").fetchone()
    assert (l["bulk_discount_cents"], l["list_unit_price_milli"], l["unit_price_net_milli"]) == (38, 790, 663)
    assert (store / f"{row['file_sha256']}.pdf").exists()


def test_same_file_twice_is_duplicate(conn, fake_pdf, tmp_path):
    ex = extractor_for("receipt_big_2pages.txt")
    import_file(conn, fake_pdf("a.pdf"), tmp_path / "r", extractor=ex)
    result = import_file(conn, fake_pdf("a.pdf"), tmp_path / "r", extractor=ex)
    assert result.status == "duplicate"
    assert _count(conn, "receipts") == 1


def test_same_receipt_different_bytes_is_duplicate_by_natural_key(conn, fake_pdf, tmp_path):
    ex = extractor_for("receipt_big_2pages.txt")
    import_file(conn, fake_pdf("a.pdf", b"%PDF-1"), tmp_path / "r", extractor=ex)
    result = import_file(conn, fake_pdf("b.pdf", b"%PDF-2"), tmp_path / "r", extractor=ex)
    assert result.status == "duplicate"
    assert _count(conn, "receipts") == 1
    assert _count(conn, "receipt_lines") == 9


def test_mismatch_is_stored_with_status(conn, fake_pdf, tmp_path):
    result = import_file(conn, fake_pdf("m.pdf"), tmp_path / "r", extractor=extractor_for("receipt_mismatch.txt"))
    assert result.status == "mismatch"
    row = conn.execute("select status, mismatch_cents, unparsed from receipts").fetchone()
    assert (row["status"], row["mismatch_cents"]) == ("mismatch", 1)
    assert "SOMETHING ODD 12" in row["unparsed"]


def test_unreadable_pdf_fails_without_writing(conn, fake_pdf, tmp_path):
    def no_text(path):
        raise NoTextLayer("scan.pdf: no text layer")
    result = import_file(conn, fake_pdf("scan.pdf"), tmp_path / "r", extractor=no_text)
    assert result.status == "failed"
    assert "no text layer" in result.reason
    assert _count(conn, "receipts") == 0
    assert not (tmp_path / "r").exists() or not any((tmp_path / "r").iterdir())


def test_not_a_receipt_fails(conn, fake_pdf, tmp_path):
    result = import_file(conn, fake_pdf("x.pdf"), tmp_path / "r", extractor=lambda p: ["hello"])
    assert (result.status, result.receipt_id) == ("failed", None)


def test_pdf_path_is_stored_relative_to_receipts_dir(conn, fake_pdf, tmp_path):
    import_file(conn, fake_pdf("a.pdf"), tmp_path / "r", extractor=extractor_for("receipt_big_2pages.txt"))
    row = conn.execute("select file_sha256, pdf_path from receipts").fetchone()
    assert row["pdf_path"] == f"{row['file_sha256']}.pdf"
