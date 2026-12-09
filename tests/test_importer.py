from colruyt_intel.ingest.importer import import_file
from colruyt_intel.ingest.pdf_text import NoTextLayer
from colruyt_intel.ingest.receipt_parser import NotAReceipt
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

    def ocr_finds_nothing(path, ctx):
        raise NotAReceipt("no article lines found on the photo")
    result = import_file(conn, fake_pdf("scan.pdf"), tmp_path / "r", extractor=no_text, ocr_reader=ocr_finds_nothing)
    assert result.status == "failed"
    assert "no article lines found on the photo" in result.reason
    assert _count(conn, "receipts") == 0
    assert not (tmp_path / "r").exists() or not any((tmp_path / "r").iterdir())


def test_not_a_receipt_fails(conn, fake_pdf, tmp_path):
    result = import_file(conn, fake_pdf("x.pdf"), tmp_path / "r", extractor=lambda p: ["hello"])
    assert (result.status, result.receipt_id) == ("failed", None)


def test_pdf_path_is_stored_relative_to_receipts_dir(conn, fake_pdf, tmp_path):
    import_file(conn, fake_pdf("a.pdf"), tmp_path / "r", extractor=extractor_for("receipt_big_2pages.txt"))
    row = conn.execute("select file_sha256, pdf_path from receipts").fetchone()
    assert row["pdf_path"] == f"{row['file_sha256']}.pdf"


def _ocr_reader_for(name, calls):
    """An OCR reader stub: parses a text fixture, records that OCR was used and what it knew."""
    from colruyt_intel.ingest.receipt_parser import parse_receipt

    def read(path, ctx):
        calls.append((path.suffix, ctx))
        return parse_receipt(fixture_pages(name))
    return read


def test_pdf_without_text_layer_is_read_with_ocr(conn, fake_pdf, tmp_path):
    calls = []

    def no_text(path):
        raise NoTextLayer("scan.pdf: no text layer")
    result = import_file(conn, fake_pdf("scan.pdf"), tmp_path / "r", extractor=no_text,
                         ocr_reader=_ocr_reader_for("receipt_topup_vouchers.txt", calls))
    assert result.status == "imported" and len(calls) == 1
    row = conn.execute("select parser_version, pdf_path from receipts").fetchone()
    assert row["parser_version"] == "ocr-1" and row["pdf_path"].endswith(".pdf")


def test_photo_goes_straight_to_ocr_and_keeps_its_suffix(conn, fake_pdf, tmp_path):
    calls = []

    def never(path):
        raise AssertionError("a photo must not go through the PDF text extractor")
    store = tmp_path / "r"
    result = import_file(conn, fake_pdf("IMG_0042.JPG", b"\xff\xd8\xff fake"), store, extractor=never,
                         ocr_reader=_ocr_reader_for("receipt_topup_vouchers.txt", calls))
    assert result.status == "imported"
    row = conn.execute("select parser_version, pdf_path from receipts").fetchone()
    assert row["parser_version"] == "ocr-1" and row["pdf_path"].endswith(".jpg")
    assert (store / row["pdf_path"]).exists()


def test_ocr_gets_known_articles_and_store_codes(conn, fake_pdf, tmp_path):
    import_file(conn, fake_pdf("a.pdf"), tmp_path / "r", extractor=extractor_for("receipt_big_2pages.txt"))
    calls = []
    import_file(conn, fake_pdf("b.jpg", b"\xff\xd8\xff other"), tmp_path / "r",
                ocr_reader=_ocr_reader_for("receipt_topup_vouchers.txt", calls))
    (_, ctx), = calls
    assert 29750 in ctx.known_articles and "3108" in ctx.known_store_codes
