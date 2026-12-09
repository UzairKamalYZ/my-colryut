"""OCR rows of a photographed receipt → ParsedReceipt, corrected with the receipt's own arithmetic.

OCR misreads digits (1,39 → 1,89 ; 2,99 → 2,89 ; qty 1 → 4 ; 23,62 → 25,62). Every pass
(differently cleaned image) makes different mistakes, and the receipt checks itself, so:

1. every pass is parsed on its own into item candidates, each with its height on the page;
2. candidates at the same height are the same printed line: their values are voted on;
3. a line's values must satisfy  qty × unit price = amount  (weight × €/kg for weighed items).
   If no pass read a consistent line, single-digit OCR confusions (3↔8, 1↔4, 5↔6 …) are tried;
4. the lines must add up to A PAYER. If they don't, the uncertain lines' other readings are tried.
5. an article number already known from earlier receipts wins over a slightly different reading,
   and its known label replaces the OCR'd one.

Lines that are still not consistent are listed in `unparsed`, so the receipt is stored with the
status "mismatch" and shows up for review. Pure function, no I/O.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from itertools import product
from statistics import median

from colruyt_intel.ingest.ocr import Pass, Row
from colruyt_intel.ingest.receipt_parser import NotAReceipt
from colruyt_intel.models import ParsedLine, ParsedReceipt

OCR_PARSER_VERSION = "ocr-1"

WEEKDAYS = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")

# Digits OCR mixes up on Colruyt receipts (one substitution at a time).
CONFUSIONS = {
    "0": "896", "1": "47", "2": "7", "3": "85", "4": "1", "5": "636", "6": "58", "7": "12",
    "8": "360", "9": "04",
}

_ARTICLE = re.compile(
    r"^[^\dA-Za-z]*(?:([ACac])[^\dA-Za-z]{0,2}[lIiJj]?[^\dA-Za-z]{0,2})?(\d{3,6})(?:[|\[\]/\\{}()!lIJj:;]|\s)+(.+)$")
_DATE = re.compile(r"(\d\d)\s?/\s?(\d\d)\s?/\s?(20\d\d)")
_TIME = re.compile(r"(?<![\d.])([01]\d|2[0-3]):([0-5]\d)(?![\d.])")
_MONEY_TOKEN = re.compile(r"^-?\d{1,4}[,.:]\d{2}$")
_UNIT_TOKEN = re.compile(r"^\d{1,4}[,.:]\d{2,3}$")
_WEIGHT_TOKEN = re.compile(r"^(\d{1,2}[,.:]\d{3})(?:kg|k9|kq|k|g|r|:|;|\.)?$", re.I)
_QTY_TOKEN = re.compile(r"^\d{1,3}$")
_FOOTER_MONEY = re.compile(r"(?:€|&|E)?\s*(\d{1,4})\s?[,.: ]\s?(\d{2})(?!\d)")
_XTRA = re.compile(r"R[ée]duction.{0,12}?(B\s?\d{3,5}).*?-\s?(\d{1,3}[,.]\d{2})")
_BULK = re.compile(r"grande\s+quantit.*?(\d{1,3}[,.]\d{2})", re.I)
_PAYMENTS = ("BANCONTACT", "MAESTRO", "VISA", "MASTERCARD", "PAYCONIQ", "EV MONIZZE", "MONIZZE", "PLUXEE",
             "SODEXO", "EDENRED", "ESPECES", "CASH")
_TABLE_HEADER = re.compile(r"D[ée]nomination|N.\s?art|Montant|Prix unitaire", re.I)
_FOOTER_START = re.compile(r"FOOD\s?INC|A\s?PAYER|TOTAL\s?MARCH|MARCHANDISES|TOT\.?\s?VIDANGES", re.I)
_OPENING_HOURS = re.compile(r"\d\d[.:]\d\d\s*-\s*\d\d[.:]\d\d|\b(?:Lu|Ve|Sa|Di)\s*[-:]")
_WEIGHED_HEADER = re.compile(r"ARTICLES\s+AU\s+POIDS|GEWICHTSARTIKELEN", re.I)


@dataclass
class _Reading:
    """One pass's reading of one article line."""
    y: float
    h: float
    article_no: int | None
    tva: str | None
    label: str
    qty: str | None = None
    unit: str | None = None
    amount: str | None = None


@dataclass
class _Line:
    y: float
    readings: list[_Reading] = field(default_factory=list)
    extra_numbers: list[tuple[str | None, str | None, str | None]] = field(default_factory=list)
    xtra: list[tuple[str, int]] = field(default_factory=list)
    bulk: list[int] = field(default_factory=list)
    # chosen values
    article_no: int | None = None
    tva: str | None = None
    label: str = ""
    options: list[tuple[float, int, int, bool, float]] = field(default_factory=list)  # qty, unit milli, cents, weighed, score


@dataclass(frozen=True)
class OcrContext:
    """What earlier receipts already tell us."""
    known_articles: dict[int, str] = field(default_factory=dict)   # article no → label as printed
    known_store_codes: dict[str, str] = field(default_factory=dict)  # store code → store name as printed


# ------------------------------------------------------------- numbers

def _norm_num(token: str) -> str:
    t = token.strip("|[](){}'\"‘’“”*_").replace("O", "0").replace("o", "0").replace("S", "5").replace("s", "5")
    t = re.sub(r"(?i)(kg|k9|kq)$", "", t)
    t = t.replace("l", "1").replace("I", "1").replace(":", ",").replace(".", ",").replace(";", ",")
    return re.sub(r"(?<=\d)r$", "", t).rstrip(",")


def _cents(text: str) -> int:
    whole, _, frac = text.replace(".", ",").partition(",")
    sign = -1 if whole.startswith("-") else 1
    return sign * (abs(int(whole or 0)) * 100 + int(frac.ljust(2, "0")[:2]))


def _milli(text: str) -> int:
    whole, _, frac = text.replace(".", ",").partition(",")
    return int(whole or 0) * 1000 + int(frac.ljust(3, "0")[:3])


def _kg(text: str) -> float:
    return float(text.replace(",", "."))


def _consistent(qty: float, unit_milli: int, amount: int, weighed: bool) -> bool:
    if amount <= 0 or unit_milli <= 0 or qty <= 0:
        return False
    if weighed:
        return abs(qty * unit_milli / 10 - amount) <= 1.01
    exact = qty * unit_milli / 10
    return abs(exact - amount) <= 1.01 if unit_milli % 10 else abs(exact - amount) < 0.5


def _variants(text: str) -> list[str]:
    """The text itself plus every single-digit OCR confusion of it."""
    out = [text]
    for i, ch in enumerate(text):
        for alt in CONFUSIONS.get(ch, ""):
            out.append(text[:i] + alt + text[i + 1:])
    return out


def _trailing_numbers(tokens: list[str]) -> tuple[list[str], int]:
    """Numeric tokens at the end of a row (skipping the junk OCR reads off the dark background
    to the right of the paper). Returns (numbers in order, index where they start)."""
    i = len(tokens) - 1
    while i >= 0 and not _is_number(tokens[i]):  # junk at the right edge
        i -= 1
    end = i
    nums: list[str] = []
    while i >= 0:
        t = tokens[i]
        if _is_number(t):
            nums.insert(0, _norm_num(t))
        elif t.strip("|[](){}!.,:;'") != "":
            break
        i -= 1
        if len(nums) == 3:
            break
    return (nums, i + 1) if end >= 0 else ([], len(tokens))


def _is_number(token: str) -> bool:
    t = _norm_num(token)
    return bool(_UNIT_TOKEN.match(t) or _WEIGHT_TOKEN.match(t) or _QTY_TOKEN.match(t))


def _split_numbers(nums: list[str]) -> tuple[str | None, str | None, str | None]:
    """[qty, unit, amount] from the last 1–3 numbers of a row."""
    nums = nums[-3:]
    qty = nums[-3] if len(nums) == 3 else None
    unit = nums[-2] if len(nums) >= 2 else None
    amount = nums[-1] if nums and _MONEY_TOKEN.match(nums[-1]) else None
    if unit is not None and not _UNIT_TOKEN.match(unit):
        unit = None
    return qty, unit, amount


# ------------------------------------------------------------- one pass

def _row_h(row: Row) -> float:
    hs = [w.h for w in row.words if len(w.text) > 1]
    return float(median(hs)) if hs else 30.0


def _clean_label(text: str) -> str:
    text = re.sub(r"[|\[\]{}\\]", " ", text)
    text = re.sub(r"(?:\s+(?:\d{1,2}|[^\w\s]+))+$", "", " " + text)  # a stray qty digit or junk at the end
    return re.sub(r"\s{2,}", " ", text).strip(" .,;:-'\"")


def _read_items(rows: Pass) -> tuple[list[_Reading], list[tuple[float, tuple]], list[tuple[float, str, int]], float, float]:
    """Article readings, numbers-only fragments and discount rows of one pass, plus the
    table's top and the footer's top (y)."""
    readings: list[_Reading] = []
    fragments: list[tuple[float, tuple]] = []
    discounts: list[tuple[float, str, int]] = []
    table_top = next((r.y for r in rows if _TABLE_HEADER.search(r.text)), None)
    for r in rows:
        if table_top is None and not _OPENING_HOURS.search(r.text):
            m = _ARTICLE.match(r.text)
            if m and _trailing_numbers(m.group(3).split())[0]:
                table_top = r.y - 1
        if table_top is not None:
            break
    if table_top is None:
        return [], [], [], 0.0, 0.0
    item_ys = []
    footer_top = float("inf")
    for r in rows:
        if r.y <= table_top or _OPENING_HOURS.search(r.text):
            continue
        text = r.text
        if _FOOTER_START.search(text) and (not item_ys or r.y > max(item_ys)):
            footer_top = min(footer_top, r.y)
            continue
        if r.y >= footer_top:
            continue
        if m := _XTRA.search(text):
            discounts.append((r.y, "xtra:" + m.group(1).replace(" ", ""), _cents(m.group(2))))
            continue
        if m := _BULK.search(text):
            discounts.append((r.y, "bulk", _cents(m.group(1))))
            continue
        tokens = text.split()
        m = _ARTICLE.match(text)
        if _WEIGHED_HEADER.search(text):
            nums, _ = _trailing_numbers(tokens)
            if nums:
                fragments.append((r.y + 0.6 * _row_h(r), _split_numbers(nums)))  # belongs to the line below
            continue
        if m:
            rest = m.group(3).split()
            nums, start = _trailing_numbers(rest)
            qty, unit, amount = _split_numbers(nums)
            label = _clean_label(" ".join(rest[:start]) if nums else " ".join(rest))
            if not re.search(r"[A-Za-zÀ-ÿ]{2}", label):
                continue
            tva = m.group(1).upper() if m.group(1) else None
            readings.append(_Reading(r.y, _row_h(r), int(m.group(2)), tva, label, qty, unit, amount))
            item_ys.append(r.y)
            continue
        nums, start = _trailing_numbers(tokens)
        if nums and start <= 2 and any(_UNIT_TOKEN.match(n) for n in nums):
            fragments.append((r.y, _split_numbers(nums)))
    if footer_top == float("inf"):
        footer_top = (max(item_ys) + 1) if item_ys else 0.0
    return readings, fragments, discounts, table_top, footer_top


# ------------------------------------------------------------- merge passes

def _cluster(readings: list[_Reading]) -> list[_Line]:
    if not readings:
        return []
    h = median(r.h for r in readings)
    lines: list[_Line] = []
    for r in sorted(readings, key=lambda r: r.y):
        if lines and abs(r.y - lines[-1].y) <= 0.6 * h:
            lines[-1].readings.append(r)
            lines[-1].y = median(x.y for x in lines[-1].readings)
        else:
            lines.append(_Line(r.y, [r]))
    return lines


def _attach(lines: list[_Line], y: float, h: float) -> _Line | None:
    best = min(lines, key=lambda line: abs(line.y - y), default=None)
    return best if best is not None and abs(best.y - y) <= 1.2 * h else None


def _choose_article(line: _Line, ctx: OcrContext) -> None:
    votes = Counter(r.article_no for r in line.readings if r.article_no)
    known = ctx.known_articles
    chosen = None
    for art, _ in votes.most_common():
        if art in known:
            chosen = art
            break
    if chosen is None and known:
        for art, _ in votes.most_common():
            hits = {int(v) for v in _variants(str(art)) if v.isdigit() and int(v) in known}
            if len(hits) == 1:
                chosen = hits.pop()
                break
    if chosen is None and votes:
        chosen = votes.most_common(1)[0][0]
    line.article_no = chosen
    tvas = Counter(r.tva for r in line.readings if r.tva)
    line.tva = tvas.most_common(1)[0][0] if tvas else "A"
    if chosen in known:
        line.label = known[chosen]
    else:
        labels = Counter(r.label for r in line.readings if r.article_no == chosen) or Counter(r.label for r in line.readings)
        line.label = max(labels, key=lambda lab: (labels[lab] - 2 * bool(re.search(r"\d{5,}", lab)), len(lab)))


def _choose_numbers(line: _Line) -> None:
    triples = [(r.qty, r.unit, r.amount) for r in line.readings] + line.extra_numbers
    q_votes = Counter(t[0] for t in triples if t[0])
    u_votes = Counter(t[1] for t in triples if t[1])
    a_votes = Counter(t[2] for t in triples if t[2])
    q_opts = list(q_votes) or ["1"]
    if "1" not in q_opts:
        q_opts.append("1")
    options: dict[tuple, float] = {}

    def consider(q: str, u: str, a: str, penalty: float) -> None:
        weighed = bool(_WEIGHT_TOKEN.match(q)) and "," in q
        try:
            qty = _kg(_WEIGHT_TOKEN.match(q).group(1)) if weighed else float(int(q))
            unit_m, amount = _milli(u), _cents(a)
        except (ValueError, AttributeError):
            return
        if not _consistent(qty, unit_m, amount, weighed):
            return
        score = q_votes.get(q, 0) + u_votes.get(u, 0) + 1.5 * a_votes.get(a, 0) - penalty
        key = (qty, unit_m, amount, weighed)
        options[key] = max(options.get(key, -1e9), score)

    for q, u, a in product(q_opts, list(u_votes), list(a_votes)):
        consider(q, u, a, 0.0)
    if not options:  # try one OCR confusion in one field
        for q, u, a in product(q_opts, list(u_votes), list(a_votes)):
            for alt in _variants(u)[1:]:
                consider(q, alt, a, 1.0)
            for alt in _variants(a)[1:]:
                consider(q, u, alt, 1.0)
            for alt in _variants(q)[1:]:
                consider(alt, u, a, 1.2)
    if not options and a_votes:  # only the amount is readable: assume qty 1 × amount
        a = a_votes.most_common(1)[0][0]
        if not u_votes:
            consider("1", a, a, 2.0)
    line.options = sorted(((k[0], k[1], k[2], k[3], s) for k, s in options.items()), key=lambda o: -o[4])


# ------------------------------------------------------------- header & footer

def _header(passes: list[Pass]) -> tuple[datetime, str, str | None]:
    dates, times, stores, addresses = Counter(), Counter(), Counter(), Counter()
    for rows in passes:
        for i, r in enumerate(rows):
            m = _DATE.search(r.text)
            if not m:
                continue
            try:
                d = datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            except ValueError:
                continue
            dates[d] += 1
            for near in rows[i:i + 2]:
                for t in _TIME.finditer(near.text):
                    if 6 <= int(t.group(1)) <= 22:
                        times[(int(t.group(1)), int(t.group(2)))] += 1
            if i + 1 < len(rows):
                name = re.match(r"^\W*([A-Z][A-Z0-9.' -]{2,}?)(?=\s+(?:\d{1,2}[:/]|T[ée]l|[A-Z][a-z]|\W*$)|\s{2})",
                                rows[i + 1].text)
                if name:
                    stores[re.sub(r"\s+", " ", name.group(1)).strip(" .")] += 1
            for k, nxt in enumerate(rows[i + 2:i + 4]):
                addr = re.match(r"^\W*([A-Z0-9][A-Z0-9 .'-]{3,}?)\s+(?:[.:]|Ve|Sa|Lu|Di)\b", nxt.text)
                if addr:
                    addresses[(k, addr.group(1).strip(" .-"))] += 1
            break
    if not dates:
        raise NotAReceipt("could not read the receipt date on the photo")
    day = dates.most_common(1)[0][0]
    hh, mm = times.most_common(1)[0][0] if times else (0, 0)
    store = stores.most_common(1)[0][0] if stores else ""
    by_pos: dict[int, Counter] = {}
    for (k, text), n in addresses.items():
        by_pos.setdefault(k, Counter())[text] += n
    address = ", ".join(by_pos[k].most_common(1)[0][0] for k in sorted(by_pos)) or None
    return day.replace(hour=hh, minute=mm), store, address


def _footer(passes: list[Pass], footer_tops: list[float]) -> tuple[Counter, Counter, list[str], Counter]:
    """Money values seen in the footer, VIDANGES values, payment labels, store-code candidates."""
    money, deposits, codes = Counter(), Counter(), Counter()
    payments: list[str] = []
    for rows, top in zip(passes, footer_tops):
        for r in rows:
            if r.y < top - 5:
                continue
            text = r.text
            vals = [_cents(f"{a},{b}") for a, b in _FOOTER_MONEY.findall(text)]
            for v in vals:
                money[v] += 1
            if re.search(r"VIDANGES", text, re.I):
                for v in vals:
                    deposits[v] += 1
            for p in _PAYMENTS:
                if p in text.upper() and p not in payments and not any(p in q for q in payments):
                    payments.append(p)
            if re.search(r"047|BANCONTACT|Total pay", text):
                for c in re.findall(r"(?<!\d)(\d{4})(?!\d)", text):
                    codes[c] += 1
    return money, deposits, payments, codes


# ------------------------------------------------------------- main

def parse_ocr(pages: list[list[Pass]], ctx: OcrContext | None = None) -> ParsedReceipt:
    """`pages[page][pass]` = rows of one OCR pass over one page."""
    ctx = ctx or OcrContext()
    if not pages or not pages[0]:
        raise NotAReceipt("no text found on the photo")
    purchased_at, store, address = _header(pages[0])

    all_lines: list[tuple[int, _Line]] = []
    last_page_tops: list[float] = []
    for page_no, passes in enumerate(pages, start=1):
        readings, fragments, discounts, tops = [], [], [], []
        for rows in passes:
            rd, fr, dc, _, footer_top = _read_items(rows)
            readings += rd
            fragments += fr
            discounts += dc
            tops.append(footer_top)
        lines = _cluster(readings)
        h = median(r.h for r in readings) if readings else 30.0
        # a line seen by only one weak pass is probably noise
        lines = [ln for ln in lines if len(ln.readings) >= 2 or len(passes) == 1]
        for y, triple in fragments:
            if (target := _attach(lines, y, h)) is not None:
                target.extra_numbers.append(triple)
        for y, kind, cents in discounts:
            above = [ln for ln in lines if ln.y < y]
            if above:
                target = above[-1]
                if kind == "bulk":
                    target.bulk.append(cents)
                else:
                    target.xtra.append((kind[5:], cents))
        for ln in lines:
            _choose_article(ln, ctx)
            _choose_numbers(ln)
            all_lines.append((page_no, ln))
        last_page_tops = tops
    if not all_lines:
        raise NotAReceipt("no article lines found on the photo")

    money, deposits_votes, payment_labels, codes = _footer(pages[-1], last_page_tops)

    # pick one reading per line, then make the total add up if it doesn't yet
    picks = [0 if ln.options else None for _, ln in all_lines]

    def total(p) -> int:
        s = 0
        for (_, ln), i in zip(all_lines, p):
            if i is not None:
                s += ln.options[i][2] - sum(c for _, c in ln.xtra[:1])
        return s

    footer_vals = [v for v, _ in money.most_common() if v > 0]
    if footer_vals and total(picks) not in money:
        for idx, (_, ln) in enumerate(all_lines):
            for alt in range(1, len(ln.options)):
                trial = picks.copy()
                trial[idx] = alt
                if total(trial) in money:
                    picks = trial
                    break
            else:
                continue
            break

    parsed: list[ParsedLine] = []
    unparsed: list[str] = []
    for n, ((page_no, ln), pick) in enumerate(zip(all_lines, picks), start=1):
        if pick is None or ln.article_no is None:
            unparsed.append(f"OCR: could not read the prices of '{ln.label}' (art. {ln.article_no})")
            continue
        qty, unit_m, amount, weighed, _ = ln.options[pick]
        if len(ln.options) > 1 and ln.options[1][4] >= ln.options[0][4] and pick == 0 and total(picks) not in money:
            unparsed.append(f"OCR: unsure about '{ln.label}' {amount / 100:.2f}")
        xtra_code, xtra = (ln.xtra[0] if ln.xtra else (None, 0))
        parsed.append(ParsedLine(
            line_no=len(parsed) + 1, tva=ln.tva, article_no=ln.article_no, raw_label=ln.label,
            qty=qty if weighed else int(qty), is_weighed=weighed, unit_price_net_milli=unit_m,
            amount_cents=amount, bulk_discount_cents=Counter(ln.bulk).most_common(1)[0][0] if ln.bulk else 0,
            xtra_discount_cents=xtra, xtra_code=xtra_code, page=page_no))

    computed = sum(l.amount_cents for l in parsed) - sum(l.xtra_discount_cents for l in parsed)
    if computed in money:
        paid = computed
    elif footer_vals:
        bigger = [v for v in footer_vals if v >= 0.5 * computed] or footer_vals
        paid = max(bigger, key=lambda v: (money[v], v))
        unparsed.append(f"OCR: lines add up to {computed / 100:.2f}, receipt says {paid / 100:.2f}")
    else:
        paid = computed
        unparsed.append("OCR: could not read the total (A PAYER)")
    deposits = next((v for v, _ in deposits_votes.most_common() if v < paid), 0) if deposits_votes else 0
    if deposits and deposits not in money:
        deposits = 0
    food = sum(l.amount_cents - l.xtra_discount_cents for l in parsed if l.tva != "C")
    store_code = next((c for c, _ in codes.most_common() if c in ctx.known_store_codes), None)
    if store_code is not None:
        store = ctx.known_store_codes[store_code] or store  # same spelling as that store's other receipts
    elif codes:
        store_code = codes.most_common(1)[0][0]

    return ParsedReceipt(
        purchased_at=purchased_at,
        weekday_label=WEEKDAYS[purchased_at.weekday()],
        store_name=store,
        store_address=address,
        store_code=store_code,
        cashier=None,
        lines=tuple(parsed),
        food_inc_cents=food,
        total_merchandise_cents=paid - deposits,
        deposits_cents=deposits,
        paid_cents=paid,
        bulk_discount_total_cents=sum(l.bulk_discount_cents for l in parsed),
        xtra_discount_total_cents=sum(l.xtra_discount_cents for l in parsed),
        payments=tuple((p, paid) for p in payment_labels[:1]),
        pages=len(pages),
        unparsed=tuple(unparsed),
    )
