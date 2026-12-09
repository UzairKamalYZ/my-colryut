import pytest

from colruyt_intel.pricing.variants import name_without_size, parse_content


@pytest.mark.parametrize("content, expected", [
    ("1L", (1.0, "L")),
    ("6x1L", (6.0, "L")),
    ("6 x 1,5 L", (9.0, "L")),
    ("500g", (0.5, "KG")),
    ("1kg", (1.0, "KG")),
    ("33cl", (0.33, "L")),
    ("750 ml", (0.75, "L")),
    ("10st", (10.0, "ST")),
    ("12 stuks", (12.0, "ST")),
    ("per kg", (None, None)),
    (None, (None, None)),
    ("", (None, None)),
])
def test_parse_content(content, expected):
    size, unit = parse_content(content)
    assert (round(size, 6) if size is not None else None, unit) == expected


@pytest.mark.parametrize("name, expected", [
    ("yoghurt vol Brik", "yoghurt vol Brik"),
    ("wasmiddel 2,5L 50 sc", "wasmiddel"),
    ("cola zero 6x1.5L", "cola zero"),
    ("melk halfvol 1 L", "melk halfvol"),
    ("koffie 500g bonen", "koffie bonen"),
])
def test_name_without_size(name, expected):
    assert name_without_size(name) == expected
