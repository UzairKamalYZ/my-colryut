"""Photo / scanned receipts → OCR rows.

A phone photo saved as a PDF has no text layer, so pdfplumber reads nothing. Here:

1. load the page images (PDF pages rendered at 300 dpi, or a JPG/PNG/WebP file);
2. clean each image: straighten it, remove shadows, enlarge it;
3. run Tesseract (French + Dutch) on a few differently cleaned versions of the same image.
   Each version makes different mistakes, so ocr_parser can vote between them;
4. group the words into rows by their height on the page (Tesseract sometimes splits one
   receipt line in two, or joins two).

Needs the `tesseract` program with the `fra` and `nld` languages
(`sudo apt install tesseract-ocr tesseract-ocr-fra tesseract-ocr-nld`).
"""
from __future__ import annotations

import csv
import io
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
RENDER_DPI = 300
MIN_WIDTH = 2400  # receipts are narrow; small photos are enlarged to about this width
LANGS = "fra+nld"


class OcrUnavailable(Exception):
    """Tesseract (or its French/Dutch data) is not installed."""


class UnreadableImage(Exception):
    """The file could not be opened as an image."""


@dataclass(frozen=True)
class Word:
    text: str
    x: int
    y: int
    w: int
    h: int
    conf: float
    line: tuple[int, int, int] = (0, 0, 0)  # Tesseract's own line id (follows a slanted baseline)

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


@dataclass(frozen=True)
class Row:
    """One printed line as one OCR pass read it. `y` is the row's centre on the page."""
    y: float
    words: tuple[Word, ...]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


# One OCR pass over one page: rows, top to bottom.
Pass = list[Row]


def is_image_file(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_SUFFIXES


def check_tesseract() -> None:
    exe = shutil.which("tesseract")
    if not exe:
        raise OcrUnavailable("tesseract is not installed (sudo apt install tesseract-ocr tesseract-ocr-fra tesseract-ocr-nld)")
    langs = subprocess.run([exe, "--list-langs"], capture_output=True, text=True).stdout.split()
    missing = [lang for lang in LANGS.split("+") if lang not in langs]
    if missing:
        raise OcrUnavailable(f"tesseract language data missing: {', '.join(missing)} "
                             f"(sudo apt install {' '.join('tesseract-ocr-' + m for m in missing)})")


def load_images(path: Path) -> list[np.ndarray]:
    """BGR images, one per page."""
    if is_image_file(path):
        img = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise UnreadableImage(f"{path.name}: not a readable image")
        return [img]
    import pypdfium2 as pdfium  # installed with pdfplumber

    try:
        pdf = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        raise UnreadableImage(f"{path.name}: not a readable PDF ({exc})") from exc
    try:
        pages = []
        for page in pdf:
            rgb = page.render(scale=RENDER_DPI / 72).to_numpy()[:, :, :3]
            pages.append(np.ascontiguousarray(rgb[:, :, ::-1]))
        return pages
    finally:
        pdf.close()


# ---------------------------------------------------------------- cleaning

def _flatten_shadows(gray: np.ndarray) -> np.ndarray:
    """Divide by the blurred background: shadows and uneven light become plain white."""
    background = cv2.medianBlur(cv2.dilate(gray, np.ones((7, 7), np.uint8)), 31)
    return cv2.divide(gray, background, scale=255)


def _crop_to_paper(img: np.ndarray) -> np.ndarray:
    """Cut away the table/background around the receipt and undo the camera's perspective
    when the paper's four corners are clearly visible. Leaves the image alone otherwise."""
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, None, fx=0.25, fy=0.25)
    _, mask = cv2.threshold(cv2.GaussianBlur(small, (5, 5), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return img
    paper = max(contours, key=cv2.contourArea)
    if cv2.contourArea(paper) < 0.3 * small.size:
        return img
    quad = cv2.approxPolyDP(paper, 0.02 * cv2.arcLength(paper, True), True)
    if len(quad) == 4 and cv2.contourArea(quad) > 0.3 * small.size:
        pts = quad.reshape(4, 2).astype(np.float32) * 4
        s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
        tl, br, tr, bl = pts[np.argmin(s)], pts[np.argmax(s)], pts[np.argmin(d)], pts[np.argmax(d)]
        width = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
        height = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
        if width > 0.3 * w and height > 0.3 * h:
            src = np.array([tl, tr, br, bl], np.float32)
            dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], np.float32)
            return cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (width, height))
    x, y, bw, bh = (v * 4 for v in cv2.boundingRect(paper))
    return img[y:y + bh, x:x + bw]


def _deskew(gray: np.ndarray) -> np.ndarray:
    """Rotate so the printed lines are horizontal (small angles only)."""
    ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((1, 25), np.uint8))  # letters → line blobs
    contours, _ = cv2.findContours(ink, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    angles = []
    for c in contours:
        (_, _), (cw, ch), angle = cv2.minAreaRect(c)
        if cw < ch:
            cw, ch, angle = ch, cw, angle - 90
        if cw > 150 and cw > 5 * ch:
            angles.append(angle)
    if not angles:
        return gray
    angle = float(np.median(angles))
    if abs(angle) < 0.2 or abs(angle) > 10:
        return gray
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)


def prepare(img: np.ndarray) -> np.ndarray:
    """Colour photo → straight, shadow-free, enlarged grey page."""
    img = _crop_to_paper(img)
    gray = _flatten_shadows(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    if gray.shape[1] < MIN_WIDTH:
        f = MIN_WIDTH / gray.shape[1]
        gray = cv2.resize(gray, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    return _deskew(gray)


def variants(gray: np.ndarray) -> list[np.ndarray]:
    """Differently cleaned versions of the same page (same size, so rows line up)."""
    adaptive = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)
    otsu = cv2.threshold(cv2.GaussianBlur(gray, (3, 3), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    sharp = cv2.addWeighted(gray, 1.6, cv2.GaussianBlur(gray, (0, 0), 3), -0.6, 0)
    return [gray, adaptive, otsu, sharp]


# ---------------------------------------------------------------- tesseract

def ocr_words(img: np.ndarray, psm: int = 6) -> list[Word]:
    ok, png = cv2.imencode(".png", img)
    if not ok:
        raise UnreadableImage("could not encode image for OCR")
    out = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", LANGS, "--psm", str(psm), "-c", "preserve_interword_spaces=1", "tsv"],
        input=png.tobytes(), capture_output=True, timeout=120,
    )
    if out.returncode != 0:
        raise OcrUnavailable(f"tesseract failed: {out.stderr.decode(errors='replace').strip()[:200]}")
    words = []
    for r in csv.DictReader(io.StringIO(out.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (r.get("text") or "").strip()
        if r.get("level") != "5" or not text:
            continue
        line = (int(r["block_num"]), int(r["par_num"]), int(r["line_num"]))
        words.append(Word(text, int(r["left"]), int(r["top"]), int(r["width"]), int(r["height"]), float(r["conf"]), line))
    return words


def group_rows(words: list[Word]) -> Pass:
    """Words → rows, using Tesseract's own lines: they follow the baseline, so a curled or
    slanted receipt line stays one row. Lines Tesseract split in two are joined again by
    ocr_parser, which knows what an article line looks like."""
    lines: dict[tuple[int, int, int], list[Word]] = {}
    for word in words:
        lines.setdefault(word.line, []).append(word)
    rows = [Row(float(np.mean([w.cy for w in ws])), tuple(sorted(ws, key=lambda w: w.x))) for ws in lines.values()]
    return sorted(rows, key=lambda r: r.y)


def ocr_passes(path: Path) -> list[list[Pass]]:
    """For each page: several OCR passes (one per cleaned variant)."""
    check_tesseract()
    pages = []
    for img in load_images(path):
        gray = prepare(img)
        pages.append([group_rows(ocr_words(v)) for v in variants(gray)])
    return pages
