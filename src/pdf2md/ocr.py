"""
ocr.py — OCR fallback pipeline for image-based/scanned PDF pages.

Strategy:
    1. Render each image-only page to a high-resolution PIL Image via PyMuPDF.
    2. Pass the image through Tesseract (via pytesseract) using CPU-only inference.
    3. Post-process the raw OCR text with lightweight heuristics to infer
       headings, list items, and paragraphs.

The module degrades gracefully if the ``tesseract`` binary is not installed:
it returns a placeholder block with a clear warning instead of crashing.
"""

from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF

logger = logging.getLogger("pdf2md.ocr")

# Lazy imports to avoid hard dependency at module load time
try:
    import pytesseract
    from PIL import Image

    _TESSERACT_AVAILABLE = shutil.which("tesseract") is not None
except ImportError:
    pytesseract = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]
    _TESSERACT_AVAILABLE = False

# Resolution multiplier for rendering (72 dpi × scale → higher quality)
_RENDER_SCALE = 3.0  # 216 dpi — good balance of quality vs. speed on CPU
_TESSERACT_CONFIG = "--oem 1 --psm 3"  # LSTM engine, fully automatic page seg.


# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------


@dataclass
class OCRPageResult:
    """OCR output for a single page."""

    page_number: int  # 1-indexed
    raw_text: str
    success: bool
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def is_ocr_available() -> bool:
    """Return True if pytesseract and the tesseract binary are both available."""
    return bool(_TESSERACT_AVAILABLE and pytesseract is not None)


def ocr_page(doc: fitz.Document, page_index: int) -> OCRPageResult:
    """Run Tesseract OCR on a single PDF page rendered as a bitmap.

    Args:
        doc: An open :class:`fitz.Document`.
        page_index: 0-indexed page number.

    Returns:
        :class:`OCRPageResult` with extracted text and success flag.
    """
    page_number = page_index + 1

    if not is_ocr_available():
        msg = (
            "Tesseract is not installed or not found on PATH. "
            "Install it with: sudo apt-get install tesseract-ocr"
        )
        logger.warning("Page %d: OCR skipped — %s", page_number, msg)
        return OCRPageResult(page_number=page_number, raw_text="", success=False, error=msg)

    try:
        page = doc[page_index]
        # Render at high DPI for better OCR accuracy
        mat = fitz.Matrix(_RENDER_SCALE, _RENDER_SCALE)
        pix = page.get_pixmap(matrix=mat, colorspace=fitz.csRGB)
        # Convert to PIL Image (RGB)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

        logger.debug(
            "Page %d: running OCR on %dx%d image...",
            page_number,
            pix.width,
            pix.height,
        )

        text: str = pytesseract.image_to_string(img, config=_TESSERACT_CONFIG)
        logger.debug("Page %d: OCR extracted %d chars.", page_number, len(text))
        return OCRPageResult(page_number=page_number, raw_text=text, success=True)

    except Exception as exc:
        logger.error("Page %d: OCR failed — %s", page_number, exc)
        return OCRPageResult(
            page_number=page_number,
            raw_text="",
            success=False,
            error=str(exc),
        )


# ---------------------------------------------------------------------------
# OCR text → structured blocks (lightweight heuristics)
# ---------------------------------------------------------------------------

# Patterns for list items in OCR output
_OCR_BULLET_RE = re.compile(r"^[\-\*\•\·]\s+(.+)$")
_OCR_ORDERED_RE = re.compile(r"^\d+[\.\)]\s+(.+)$")
# Lines that look like ALL-CAPS or Title Case headings
_ALLCAPS_RE = re.compile(r"^[A-Z][A-Z\s\d\-]{3,}$")


@dataclass
class OCRBlock:
    """A structured block derived from OCR text."""

    kind: str  # "heading", "list_item", "paragraph", "code"
    text: str
    level: int = 1  # for headings: 1, 2, 3


def parse_ocr_text(raw_text: str) -> list[OCRBlock]:
    """Parse raw Tesseract output into structured :class:`OCRBlock` objects.

    This is a best-effort heuristic parser. It groups non-empty lines into
    paragraphs and tries to detect headings and list items.

    Args:
        raw_text: Raw string from ``pytesseract.image_to_string()``.

    Returns:
        List of :class:`OCRBlock` instances.
    """
    blocks: list[OCRBlock] = []
    paragraph_lines: list[str] = []

    def flush_paragraph() -> None:
        if paragraph_lines:
            text = " ".join(paragraph_lines).strip()
            if text:
                blocks.append(OCRBlock(kind="paragraph", text=text))
            paragraph_lines.clear()

    lines = raw_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.strip()

        if not stripped:
            # Blank line → flush current paragraph
            flush_paragraph()
            i += 1
            continue

        # List item detection
        if _OCR_BULLET_RE.match(stripped) or _OCR_ORDERED_RE.match(stripped):
            flush_paragraph()
            blocks.append(OCRBlock(kind="list_item", text=stripped))
            i += 1
            continue

        # Naive heading detection: short ALL-CAPS-ish lines, alone on the line
        if _ALLCAPS_RE.match(stripped) and len(stripped) < 80:
            flush_paragraph()
            blocks.append(OCRBlock(kind="heading", text=stripped.title(), level=2))
            i += 1
            continue

        # Short isolated lines surrounded by blanks → treat as heading
        # Require both: previous context is empty (paragraph_lines is empty)
        # AND next line is blank (true break after the heading candidate)
        if (
            len(stripped) < 60
            and stripped[0].isupper()
            and not paragraph_lines           # no accumulated paragraph before
            and i + 1 < len(lines)
            and not lines[i + 1].strip()      # followed by a blank line
            and not stripped.endswith(".")    # headings rarely end with a period
        ):
            flush_paragraph()
            blocks.append(OCRBlock(kind="heading", text=stripped, level=2))
            i += 1
            continue

        # Otherwise accumulate into paragraph
        paragraph_lines.append(stripped)
        i += 1

    flush_paragraph()
    return blocks
