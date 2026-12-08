"""Short, phone-sized text helpers for reasons."""
from __future__ import annotations

from datetime import date

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def ddmm(d: date) -> str:
    """11/12"""
    return d.strftime("%d/%m")


def day_label(d: date) -> str:
    """Fri 11/12"""
    return f"{WEEKDAYS[d.weekday()][:3]} {ddmm(d)}"


def eur(cents: int) -> str:
    """€2,49 (Belgian decimal comma)"""
    sign = "-" if cents < 0 else ""
    euros, rest = divmod(abs(cents), 100)
    return f"{sign}€{euros},{rest:02d}"
