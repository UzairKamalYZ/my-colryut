"""OCR parser: voting between passes and self-correction with the receipt's arithmetic.

The rows below imitate what Tesseract reads off a phone photo (made-up receipt, typical OCR
mistakes: 3↔8, 1↔4, pipes for column lines, junk from the background at the right edge)."""
import pytest

from colruyt_intel.ingest.ocr import Row, Word, group_rows
from colruyt_intel.ingest.ocr_parser import OcrContext, parse_ocr
from colruyt_intel.ingest.receipt_parser import NotAReceipt


def rows(*lines: tuple[float, str]) -> list[Row]:
    out = []
    for y, text in lines:
        x, words = 0, []
        for token in text.split():
            words.append(Word(token, x, int(y) - 15, 18 * len(token), 30, 90.0))
            x += 18 * len(token) + 18
        out.append(Row(y, tuple(words)))
    return out


HEADER = [
    (100, "Colruyt Food Retail S.A. meilleurs prix"),
    (300, "Jeudi 03/12/2026 17:42 Tél. magasin : 027 111111 Heures d'ouverture: Votre caissier :"),
    (340, "CADI TESTSTAD Tél. boucherie : 027 222222 Lu-Je : 08.00 - 20.00 Ann"),
    (380, "TESTLAAN 7 Ve : 08.00 - 21.00"),
    (420, "1000 BRUXELLES Sa : 08.00 - 20.00"),
]
FOOTER = [
    (1000, "TOTAL MARCHANDISES TOT.VIDANGES A PAYER"),
    (1040, "FOOD INC € 7,71 € 10,70 € 0,00 € 10,70"),
    (1080, "68 77 047.00.06 3102 BANCONTACT € 10,70"),
    (1120, "Total payé € 10,70"),
]


def page(items: list[tuple[float, str]], header=HEADER, footer=FOOTER) -> list[Row]:
    return rows(*header, (480, "V N°.art Dénomination Vidanges Quant. Prix unitaire Montant"), *items, *footer)


# true values: 1×2,30 ; 1×1,39 ; 2×0,887=1,77 ; C 1×2,99 ; weighed 1,006 kg × 2,24 = 2,25
PASS_A = page([
    (520, "Al 30635|EVERYDAY Oeufs M 12pc 1 | 2,30 2,30 | Ki"),
    (560, "Al 50128|BONI Wraps 6pc 370g 1 1,89 1,39 | KA"),          # unit 1,39 → 1,89
    (600, "Al 17691lEVERYDAY Lait entier 1L 2 | 0,887 1,77 |"),
    (640, "cl378368|BONI rasoir 3 lames 6pc 1 2,99 2,99 le"),
    (680, "ARTICLES AU POIDS EUR/kg"),
    (720, "Al 28696|BONI Royal Gala 6pc 1,006 2,24 2,25 Ne"),
])
PASS_B = page([
    (522, "A| 30635|EVERYDAY Oeufs M 12pc 1 | 2,80 2,30 |"),           # unit 2,30 → 2,80
    (561, "Al 50128|BONI Wraps 6pc 3709 1 | 1,39 1,39 | BS"),
    (601, "Al 17691lEVERYDAY Lait entier 1L 2 | 0,887 1,77 |"),
    (641, "c\\378368IBONI rasoir 3 lames 6pc 1 2,99 2,89 SE"),        # amount 2,99 → 2,89
    (680, "ARTICLES AU POIDS 1,006r 2,24 2,25"),                         # weight on the header row
    (721, "Al 28696/BONI Royal Gala 6pc ENT"),
])
PASS_C = page([
    (519, "[A] 30635[EVERYDAY Oeufs M 12pc 4 2,30 2,30 | KK"),        # qty 1 → 4
    (559, "Al 50128IBONI Wraps 6pc 870g 1 1,39 1,39 Cu"),
    (599, "Al 17691lEVERYDAY Lait entier 1L 2 0,887 1,77 | EM"),
    (639, "cla78368lBONI rasoir 3 lames 6pc 1 2,99 2,99"),              # article 378368 → 78368
    (680, "ARTICLES AU POIDS"),
    (719, "Al 28696[BONI Royal Gala 6pc"),
])


def by_article(receipt):
    return {l.article_no: l for l in receipt.lines}


def test_passes_are_voted_and_checked_against_the_total():
    r = parse_ocr([[PASS_A, PASS_B, PASS_C]])
    lines = by_article(r)
    assert set(lines) == {30635, 50128, 17691, 378368, 28696}
    assert (lines[30635].qty, lines[30635].unit_price_net_milli, lines[30635].amount_cents) == (1, 2300, 230)
    assert (lines[50128].unit_price_net_milli, lines[50128].amount_cents) == (1390, 139)
    assert (lines[17691].qty, lines[17691].unit_price_net_milli, lines[17691].amount_cents) == (2, 887, 177)
    assert (lines[378368].tva, lines[378368].amount_cents) == ("C", 299)
    apples = lines[28696]
    assert (apples.is_weighed, apples.qty, apples.unit_price_net_milli, apples.amount_cents) == (True, 1.006, 2240, 225)
    assert r.paid_cents == 1070 and r.mismatch_cents == 0 and r.unparsed == ()
    assert r.food_inc_cents == 1070 - 299 == 771
    assert r.payments == (("BANCONTACT", 1070),)


def test_header_date_time_store_and_code():
    r = parse_ocr([[PASS_A, PASS_B, PASS_C]])
    assert r.purchased_at.isoformat() == "2026-12-03T17:42:00"
    assert r.weekday_label == "Jeudi"
    assert r.store_name == "CADI TESTSTAD"
    assert r.store_code == "3102"


def test_known_store_code_gives_the_usual_store_name():
    r = parse_ocr([[PASS_A, PASS_B, PASS_C]], OcrContext(known_store_codes={"3102": "CADI TEST-STAD"}))
    assert (r.store_code, r.store_name) == ("3102", "CADI TEST-STAD")


def test_known_article_number_and_label_win():
    ctx = OcrContext(known_articles={378368: "BONI rasoir jetable 3 lames 6pc"})
    only_bad = page([(640, "cl378868|BONI rasoir 3 lames 6pc 1 2,99 2,99 le")],
                    footer=[(1000, "A PAYER € 2,99"), (1040, "BANCONTACT")])
    r = parse_ocr([[only_bad, only_bad]], ctx)
    (line,) = r.lines
    assert (line.article_no, line.raw_label) == (378368, "BONI rasoir jetable 3 lames 6pc")


def test_one_digit_confusion_is_repaired_when_no_pass_is_consistent():
    bad = page([(520, "Al 50128|BONI Wraps 6pc 1 1,89 1,39 |")], footer=[(1000, "A PAYER € 1,39")])
    r = parse_ocr([[bad, bad]])
    (line,) = r.lines
    assert line.amount_cents == 139 and r.mismatch_cents == 0 and r.unparsed == ()


def test_unreadable_line_is_flagged_for_review():
    bad = page([
        (520, "Al 30635|EVERYDAY Oeufs M 12pc 1 2,30 2,30"),
        (560, "Al 50128|BONI Wraps 6pc 370g ### ###"),
    ], footer=[(1000, "A PAYER € 3,69")])
    r = parse_ocr([[bad, bad]])
    assert [l.article_no for l in r.lines] == [30635]
    assert any("Wraps" in u for u in r.unparsed)


def test_total_that_does_not_add_up_is_flagged():
    bad = page([(520, "Al 30635|EVERYDAY Oeufs M 12pc 1 2,30 2,30")], footer=[(1000, "A PAYER € 9,99")])
    r = parse_ocr([[bad, bad]])
    assert r.paid_cents == 999 and r.mismatch_cents == 769
    assert r.unparsed


def test_opening_hours_rows_are_not_articles():
    r = parse_ocr([[PASS_A, PASS_B, PASS_C]])
    assert 1000 not in by_article(r) and 1140 not in by_article(r)


def test_no_date_is_not_a_receipt():
    with pytest.raises(NotAReceipt):
        parse_ocr([[rows((100, "hello world"), (200, "Al 30635|EVERYDAY Oeufs 1 2,30 2,30"))]])


def test_group_rows_keeps_tesseract_lines_together():
    w1 = Word("30635|EVERYDAY", 0, 100, 200, 30, 90, (1, 1, 1))
    w2 = Word("2,30", 900, 70, 60, 30, 90, (1, 1, 1))     # slanted: right end sits higher
    w3 = Word("7804|Kaki", 0, 150, 150, 30, 90, (1, 1, 2))
    out = group_rows([w3, w2, w1])
    assert [r.text for r in out] == ["30635|EVERYDAY 2,30", "7804|Kaki"]
