import pytest

from colruyt_intel.predict.units import parse_content


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("1L", (1.0, "L")),
        ("500g", (0.5, "kg")),
        ("2kg", (2.0, "kg")),
        ("6x100ml", (0.6, "L")),
        ("12x25g", (0.3, "kg")),
        ("4r", (4.0, "pc")),
        ("64pc", (64.0, "pc")),
        ("1,25L", (1.25, "L")),
        ("150pc", (150.0, "pc")),
        ("75cl", (0.75, "L")),
        ("6 x 1,5 L", (9.0, "L")),
        ("1l", (1.0, "L")),
        ("10st", (10.0, "pc")),
    ],
)
def test_parse_content_normalises_to_kg_l_or_pc(content, expected):
    assert parse_content(content) == expected


@pytest.mark.parametrize("content", [None, "", "  ", "a bag", "1 pack", "x100ml", "0g"])
def test_parse_content_returns_none_when_unparseable(content):
    assert parse_content(content) is None


def test_crawler_variant_unit_labels_are_understood():
    # pricing/variants.py stores sizes as KG / L / ST; bulk advice falls back to them
    assert parse_content("0.5KG") == (0.5, "kg")
    assert parse_content("6L") == (6.0, "L")
    assert parse_content("12ST") == (12.0, "pc")
