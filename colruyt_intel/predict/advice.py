"""Buy-now, delay and bulk advice (spec §7).

Every advice carries a short reason, the cents it saves and a confidence from the product's history.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from colruyt_intel.predict.basket import PREDICTABLE_CADENCES, is_lapsed, round_cents
from colruyt_intel.predict.text import day_label, ddmm, eur
from colruyt_intel.predict.types import Advice, CurrentPrice, NextTrip, ProductState, VariantPrice
from colruyt_intel.predict.units import parse_content

PRICE_MOVE_MIN_PCT = 5              # price drop (buy now) / rise (delay) vs 14 days ago
PROMO_ENDS_SOON_DAYS = 7            # promo ending by next trip + this → "ends soon"
PROMO_UNKNOWN_SAVING_CENTS = 1      # promo without price data: shown as "Promo"
BULK_MIN_UNIT_SAVING_PCT = 5        # bigger pack must be this much cheaper per kg / L / pc
SHELF_LIFE_DAYS = 120               # bigger pack must be used up within this (shelf-life proxy)
FROZEN_SHELF_LIFE_DAYS = 90
HIGH_CONFIDENCE_TRIPS = 8
HIGH_CONFIDENCE_MAX_IQR_DAYS = 3
MEDIUM_CONFIDENCE_TRIPS = 4

_KIND_ORDER = {"buy_now": 0, "delay": 1, "bulk": 2}
Confidence = Literal["high", "medium", "low"]


def advise(
    states: list[ProductState],
    prices: dict[int, CurrentPrice],
    variants: dict[int, list[VariantPrice]],
    nxt: NextTrip,
    today: date,
) -> list[Advice]:
    """All advice, grouped buy now → delay → bulk, biggest saving first within a group."""
    out: list[Advice] = []
    for s in states:
        cp = prices.get(s.product_id)
        if cp is None or s.cadence == "one-off" or is_lapsed(s, today):
            continue
        conf = confidence(s)
        for found in (_price_advice(s, cp, nxt), _bulk(s, cp, variants.get(s.product_id, []))):
            if found is not None:
                kind, reason, saving, detail = found
                out.append(Advice(kind, s.product_id, s.name, reason, saving, conf, detail))
    out.sort(key=lambda a: (_KIND_ORDER[a.kind], -a.saving_cents, a.name.casefold()))
    return out


def confidence(s: ProductState) -> Confidence:
    if (s.trips >= HIGH_CONFIDENCE_TRIPS and s.iqr_days is not None
            and s.iqr_days <= HIGH_CONFIDENCE_MAX_IQR_DAYS):
        return "high"
    if s.trips >= MEDIUM_CONFIDENCE_TRIPS:
        return "medium"
    return "low"


_Found = tuple[Literal["buy_now", "delay", "bulk"], str, int, dict]


def _price_advice(s: ProductState, cp: CurrentPrice, nxt: NextTrip) -> _Found | None:
    qty = s.typical_qty if s.typical_qty is not None else 1.0
    now, ago = cp.price_cents, cp.price_14d_ago_cents
    detail = {"price_cents": now, "price_14d_ago_cents": ago}
    if cp.promo_active:
        return _promo(s, cp, nxt, qty, detail)
    if now is None or not ago:
        return None
    move = f"in 14 days ({eur(ago)} → {eur(now)})"
    if _pct_at_least(ago - now, ago, PRICE_MOVE_MIN_PCT):
        reason = f"Price down {_pct(ago - now, ago)}% {move}"
        return "buy_now", reason, round_cents((ago - now) * qty), {"trigger": "price_drop", **detail}
    if (_pct_at_least(now - ago, ago, PRICE_MOVE_MIN_PCT)
            and s.runs_out_on is not None and s.runs_out_on > nxt.day):
        reason = f"Price up {_pct(now - ago, ago)}% {move}; you have enough until {day_label(s.runs_out_on)}"
        detail["runs_out_on"] = s.runs_out_on.isoformat()
        return "delay", reason, round_cents((now - ago) * qty), detail
    return None


def _promo(s: ProductState, cp: CurrentPrice, nxt: NextTrip, qty: float, detail: dict) -> _Found:
    now, ago = cp.price_cents, cp.price_14d_ago_cents
    reason, saving = "Promo", PROMO_UNKNOWN_SAVING_CENTS
    if now is not None and ago and ago > now:
        reason = f"Promo −{_pct(ago - now, ago)}%"
        saving = max(saving, round_cents((ago - now) * qty))
    ends_soon = cp.promo_end is not None and cp.promo_end <= nxt.day + timedelta(days=PROMO_ENDS_SOON_DAYS)
    if cp.promo_end is not None:
        reason += f" ends soon ({ddmm(cp.promo_end)})" if ends_soon else f" until {ddmm(cp.promo_end)}"
    if s.runs_out_on is not None:
        reason += f"; you'll need it by {day_label(s.runs_out_on)}"
    detail |= {
        "trigger": "promo",
        "promo_text": cp.promo_text,
        "promo_end": cp.promo_end.isoformat() if cp.promo_end else None,
        "ends_soon": ends_soon,
    }
    return "buy_now", reason, saving, detail


@dataclass(frozen=True)
class _Measure:
    """Price per normalised unit (kg / L / pc) and the pack size it came from."""
    amount: float
    unit: str
    unit_price: float


def _bulk(s: ProductState, cp: CurrentPrice, variants: list[VariantPrice]) -> _Found | None:
    # None counts as perishable: never advise stocking up on something that may spoil.
    if (s.is_perishable is not False or s.cadence not in PREDICTABLE_CADENCES
            or not s.units_per_day or cp.price_cents is None):
        return None
    own = _own_measure(s, cp.price_cents)
    if own is None:
        return None
    daily_use = s.units_per_day if s.is_weighed else s.units_per_day * own.amount
    shelf_life = FROZEN_SHELF_LIFE_DAYS if s.is_frozen else SHELF_LIFE_DAYS

    best: tuple[int, VariantPrice, _Measure, float] | None = None
    for v in variants:
        m = _variant_measure(v)
        if m is None or m.unit != own.unit or (not s.is_weighed and m.amount <= own.amount):
            continue
        if not _pct_at_least(own.unit_price - m.unit_price, own.unit_price, BULK_MIN_UNIT_SAVING_PCT):
            continue
        days = m.amount / daily_use
        if days > shelf_life:
            continue
        saving = round_cents((own.unit_price - m.unit_price) * m.amount)
        if best is None or saving > best[0]:
            best = (saving, v, m, days)
    if best is None:
        return None

    saving, v, m, days = best
    label = v.content or f"{m.amount:g}{m.unit}"
    pct = _pct(own.unit_price - m.unit_price, own.unit_price)
    reason = (f"{label} at {eur(round_cents(m.unit_price))}/{m.unit} vs "
              f"{eur(round_cents(own.unit_price))}/{own.unit} (−{pct}%); used up in ~{round_cents(days)} days")
    detail = {
        "technical_article_no": v.technical_article_no,
        "variant_name": v.name,
        "content": v.content,
        "price_cents": v.price_cents,
        "unit": m.unit,
        "unit_price_cents": round_cents(m.unit_price),
        "current_unit_price_cents": round_cents(own.unit_price),
        "days_to_use": round_cents(days),
        "shelf_life_days": shelf_life,
    }
    return "bulk", reason, saving, detail


def _own_measure(s: ProductState, price_cents: int) -> _Measure | None:
    if s.is_weighed:
        return _Measure(1.0, "kg", float(price_cents))   # price is already per kg
    parsed = parse_content(s.content)
    if parsed is None:
        return None
    amount, unit = parsed
    return _Measure(amount, unit, price_cents / amount)


def _variant_measure(v: VariantPrice) -> _Measure | None:
    parsed = parse_content(v.content)
    if parsed is None and v.unit_size and v.unit:
        parsed = parse_content(f"{v.unit_size:g}{v.unit}")
    if parsed is None:
        return None
    amount, unit = parsed
    return _Measure(amount, unit, v.price_cents / amount)


def _pct_at_least(diff: float, base: float, pct: int) -> bool:
    """diff / base ≥ pct %, compared without float division at the boundary."""
    return base > 0 and diff * 100 >= pct * base


def _pct(diff: float, base: float) -> int:
    return round_cents(diff * 100 / base)
