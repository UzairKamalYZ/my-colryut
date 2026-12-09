"""Parse Colruyt content strings ("1L", "6x100ml", "4r") into a normalised (amount, unit).

Units are normalised to "kg", "L" or "pc" so bulk advice only ever compares like with like.
"""
from __future__ import annotations

import re

# suffix → (normalised unit, factor to that unit)
_UNITS: dict[str, tuple[str, float]] = {
    "kg": ("kg", 1.0),
    "g": ("kg", 0.001),
    "l": ("L", 1.0),
    "dl": ("L", 0.1),
    "cl": ("L", 0.01),
    "ml": ("L", 0.001),
    "pc": ("pc", 1.0),
    "pcs": ("pc", 1.0),
    "st": ("pc", 1.0),
    "stuk": ("pc", 1.0),
    "stuks": ("pc", 1.0),
    "r": ("pc", 1.0),  # rolls (toilet paper, kitchen roll)
    "rol": ("pc", 1.0),
    "rollen": ("pc", 1.0),
}

_CONTENT = re.compile(
    r"^\s*(?:(?P<count>\d+)\s*[x×]\s*)?(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<unit>[a-z]+)\s*$",
    re.IGNORECASE,
)


def parse_content(content: str | None) -> tuple[float, str] | None:
    """"6x100ml" → (0.6, "L"), "500g" → (0.5, "kg"), "4r" → (4.0, "pc"); None if unparseable."""
    if not content:
        return None
    m = _CONTENT.match(content)
    if not m:
        return None
    unit = _UNITS.get(m["unit"].lower())
    if unit is None:
        return None
    name, factor = unit
    count = int(m["count"]) if m["count"] else 1
    amount = round(count * float(m["amount"].replace(",", ".")) * factor, 6)
    if amount <= 0:
        return None
    return amount, name
