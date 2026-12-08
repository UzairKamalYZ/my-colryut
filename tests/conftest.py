from pathlib import Path

import pytest

from colruyt_intel.db.schema import connect, init_db

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_pages(name: str) -> list[str]:
    text = (FIXTURES / name).read_text()
    return [p.split("\n", 1)[1] for p in text.split("=== page ")[1:]]


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "db" / "colruyt.db")
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def fake_pdf(tmp_path):
    """Write a fake PDF file; the extractor stub decides which fixture text it 'contains'."""
    def make(name: str, content: bytes = b"%PDF-fake") -> Path:
        path = tmp_path / "in" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path
    return make
