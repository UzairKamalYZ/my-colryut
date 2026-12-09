"""PDF → normalised layout text, one string per page."""
from __future__ import annotations

import re
from pathlib import Path

import pdfplumber

_SPACES = re.compile(r" {2,}")


class NoTextLayer(Exception):
    """The PDF has no extractable text (a scanned image): the importer then reads it with OCR."""


def normalise(text: str) -> str:
    lines = (_SPACES.sub("  ", raw).strip() for raw in text.splitlines())
    return "\n".join(line for line in lines if line)


def extract_pages(path: Path) -> list[str]:
    with pdfplumber.open(path) as pdf:
        pages = [normalise(page.extract_text(layout=True) or "") for page in pdf.pages]
    if not any(pages):
        raise NoTextLayer(f"{path.name}: no text layer")
    return pages
