"""Parse the normalised layout text of a Colruyt receipt (French layout) into a ParsedReceipt.

Pure function, no I/O. Lines are read in order through three states: header, table, footer.
Discount lines belong to the last item line seen (also across page breaks).
"""
from __future__ import annotations

import re
from datetime import datetime

from colruyt_intel.models import ParsedLine, ParsedReceipt

PARSER_VERSION = "1"


class NotAReceipt(Exception):
    """The text does not look like a Colruyt receipt."""


_NUM = r"\d+(?:\.\d{3})*,\d{2}"
_WEEKDAYS = "Lundi|Mardi|Mercredi|Jeudi|Vendredi|Samedi|Dimanche"

HEADER = re.compile(rf"^({_WEEKDAYS}) (\d\d/\d\d/\d{{4}}) (\d\d:\d\d)\b")
STORE = re.compile(r"^(.+?)\s+Tél\. boucherie\b.*?\d\d\.\d\d - \d\d\.\d\d\s*(.*)$")
ADDRESS = re.compile(r"^(.+?)\s{2}(?:Ve|Sa|Di)\s{2}:")
TABLE_START = re.compile(r"^A\s+INC EUR")
ITEM = re.compile(r"^(?:([AC])\s+)?(\d{3,6})\s+(.+?)\s{1,2}(\d+)\s(\d+,\d{2,3})\s{1,2}(-?\d+,\d{2})$")
WEIGHED = re.compile(r"^(?:([AC])\s+)?(\d{3,6})\s+(.+?)\s{1,2}(\d+,\d{3})kg\s(\d+,\d{2})\s(\d+,\d{2})$")
BULK = re.compile(r"^Réduction sur vos achats en grande quantité\s*:\s*€\s*(" + _NUM + r")")
XTRA = re.compile(r"^(?:[AC]\s+)?Réduction\s+(B\d+)\s+[\d,]+%\s+(-" + _NUM + r")$")
FOOTER_LABELS = re.compile(r"^FOOD INC\b.*A PAYER")
FOOTER_VALUES = re.compile(r"€\s*(" + _NUM + r")")
STORE_CODE = re.compile(r"^\d+ \d+ \d{3}\.\d\d\.\d\d (\d{4})\b")
PAYMENT = re.compile(r"(?:^|\s{2})([A-Z][A-Z/ .&-]*[A-Z])\s{2}€\s{2}(" + _NUM + r")$")
TOTAL_PAID = re.compile(r"Total payé\s{2}€\s{2}(" + _NUM + r")$")
REFUND = re.compile(r"^Remboursement\s{2}€\s{2}(" + _NUM + r")$")

IGNORED_IN_TABLE = (
    re.compile(r"^ARTICLES AU POIDS"),
    re.compile(r"^(?:[AC]\s+)?Extra point avec Greenscore"),
    re.compile(r"^Ticket parking"),
    re.compile(r"^Votre réduction totale"),
    re.compile(r"^\(déjà calculée"),
    re.compile(r"^Réduction totale avec Xtra"),
    re.compile(r"^[TV]$"),
    re.compile(r"^V Nø\.art"),
)


def cents(text: str) -> int:
    whole, _, frac = text.replace(".", "").partition(",")
    sign = -1 if whole.startswith("-") else 1
    return sign * (abs(int(whole)) * 100 + int(frac.ljust(2, "0")[:2]))


def milli(text: str) -> int:
    """'0,887' → 887 ; '1,49' → 1490 (tenths of a cent)."""
    whole, _, frac = text.partition(",")
    return int(whole) * 1000 + int(frac.ljust(3, "0")[:3])


def kg(text: str) -> float:
    return float(text.replace(",", "."))


def parse_receipt(pages: list[str]) -> ParsedReceipt:
    state = "header"
    header: dict = {}
    lines: list[dict] = []
    unparsed: list[str] = []
    footer_values: list[int] | None = None
    store_code = None
    payments: list[tuple[str, int]] = []
    total_paid = refund = None
    after_header = 0

    for page_no, page in enumerate(pages, start=1):
        for raw in page.splitlines():
            text = raw.strip()
            if not text:
                continue

            if state == "header":
                m = HEADER.match(text)
                if m and "purchased_at" not in header:
                    header["weekday"] = m.group(1)
                    header["purchased_at"] = datetime.strptime(f"{m.group(2)} {m.group(3)}", "%d/%m/%Y %H:%M")
                    after_header = 1
                    continue
                if after_header == 1:
                    sm = STORE.match(text)
                    header["store_name"] = (sm.group(1) if sm else text).strip()
                    header["cashier"] = (sm.group(2).strip() or None) if sm else None
                    after_header = 2
                    continue
                if after_header >= 2 and after_header <= 3:
                    am = ADDRESS.match(text)
                    if am:
                        header.setdefault("address", []).append(am.group(1).strip())
                    after_header += 1
                if TABLE_START.match(text) and "purchased_at" in header:
                    state = "table"
                continue

            if state == "table" and TABLE_START.match(text):
                continue  # repeated table header on a new page
            if state == "table" and page_no > 1 and _is_page_header(text):
                continue

            if state == "table":
                if FOOTER_LABELS.match(text):
                    state = "footer"
                    continue
                if m := WEIGHED.match(text):
                    lines.append(dict(tva=m.group(1), article_no=int(m.group(2)), raw_label=m.group(3).strip(),
                                      qty=kg(m.group(4)), is_weighed=True, unit_price_net_milli=milli(m.group(5)),
                                      amount_cents=cents(m.group(6)), page=page_no))
                    continue
                if m := ITEM.match(text):
                    lines.append(dict(tva=m.group(1), article_no=int(m.group(2)), raw_label=m.group(3).strip(),
                                      qty=int(m.group(4)), is_weighed=False, unit_price_net_milli=milli(m.group(5)),
                                      amount_cents=cents(m.group(6)), page=page_no))
                    continue
                if m := BULK.match(text):
                    if lines:
                        lines[-1]["bulk_discount_cents"] = lines[-1].get("bulk_discount_cents", 0) + cents(m.group(1))
                    else:
                        unparsed.append(text)
                    continue
                if m := XTRA.match(text):
                    if lines:
                        lines[-1]["xtra_discount_cents"] = lines[-1].get("xtra_discount_cents", 0) - cents(m.group(2))
                        lines[-1]["xtra_code"] = m.group(1)
                    else:
                        unparsed.append(text)
                    continue
                if any(p.match(text) for p in IGNORED_IN_TABLE):
                    continue
                unparsed.append(text)
                continue

            if state == "footer":
                if footer_values is None:
                    values = FOOTER_VALUES.findall(text)
                    if len(values) == 4:
                        footer_values = [cents(v) for v in values]
                    # anything else here is a page break (page header / table header) before the values
                    continue
                if store_code is None and (m := STORE_CODE.match(text)):
                    store_code = m.group(1)
                if m := TOTAL_PAID.search(text):
                    total_paid = cents(m.group(1))
                    state = "end"
                    continue
                if m := PAYMENT.search(text):
                    payments.append((m.group(1), cents(m.group(2))))
                continue

            if state == "end":
                if m := REFUND.match(text):
                    refund = cents(m.group(1))
                continue

    if "purchased_at" not in header or footer_values is None or len(footer_values) != 4:
        raise NotAReceipt("no receipt header/footer found")

    food, merchandise, deposits, a_payer = footer_values
    paid = total_paid - (refund or 0) if total_paid is not None else a_payer
    parsed_lines = tuple(ParsedLine(line_no=i, **l) for i, l in enumerate(lines, start=1))
    return ParsedReceipt(
        purchased_at=header["purchased_at"],
        weekday_label=header["weekday"],
        store_name=header.get("store_name", ""),
        store_address=", ".join(header["address"]) if header.get("address") else None,
        store_code=store_code,
        cashier=header.get("cashier"),
        lines=parsed_lines,
        food_inc_cents=food,
        total_merchandise_cents=merchandise,
        deposits_cents=deposits,
        paid_cents=paid,
        bulk_discount_total_cents=sum(l.bulk_discount_cents for l in parsed_lines),
        xtra_discount_total_cents=sum(l.xtra_discount_cents for l in parsed_lines),
        payments=tuple(payments),
        pages=len(pages),
        unparsed=tuple(unparsed),
    )


_PAGE_HEADER = (
    re.compile(r"^L'institut Quality Control"),
    re.compile(r"^(et le caractère|figurant sur|De gegevens|door het Instituut|juistheid en)"),
    re.compile(r"^Colruyt Food Retail"),
    re.compile(r"^TVA-BE"),
    re.compile(r"^[\d.]+$"),
)


def _is_page_header(text: str) -> bool:
    return any(p.match(text) for p in _PAGE_HEADER)
