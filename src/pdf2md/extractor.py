"""
extractor.py — Core PDF text/structure extraction using PyMuPDF (fitz).

This module analyses font metrics per text span to classify each block as:
    - HEADING (level 1–3, based on font-size ratio to body text)
    - PARAGRAPH
    - LIST_ITEM (detected via bullet/number prefixes)
    - CODE_BLOCK (detected via monospace font name)

It also determines whether a page has a usable text layer or is image-only,
which triggers the OCR fallback pipeline.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Iterator, Optional

import fitz  # PyMuPDF

logger = logging.getLogger("pdf2md.extractor")

# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


class BlockType(Enum):
    HEADING_1 = auto()
    HEADING_2 = auto()
    HEADING_3 = auto()
    PARAGRAPH = auto()
    LIST_ITEM = auto()
    CODE_BLOCK = auto()
    TABLE_PLACEHOLDER = auto()  # inserted by table_extractor later


@dataclass
class TextSpan:
    """A single styled run of text within a line."""

    text: str
    bold: bool = False
    italic: bool = False
    monospace: bool = False
    font_size: float = 0.0


@dataclass
class ContentBlock:
    """An extracted, classified block of content from a PDF page."""

    block_type: BlockType
    spans: list[TextSpan] = field(default_factory=list)
    raw_text: str = ""
    page_number: int = 0  # 1-indexed
    bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)


@dataclass
class PageContent:
    """All extracted content for a single page."""

    page_number: int  # 1-indexed
    blocks: list[ContentBlock] = field(default_factory=list)
    is_image_only: bool = False


# ---------------------------------------------------------------------------
# Heuristics / constants
# ---------------------------------------------------------------------------

# Bullet list prefixes (Unicode bullets, dashes, asterisks)
_BULLET_RE = re.compile(r"^[\u2022\u2023\u25E6\u2043\u2219\-\*\+]\s+")
# Ordered list prefixes: "1.", "1)", "a.", "i."
_ORDERED_RE = re.compile(r"^(\d+\.|\d+\)|\([a-z]\)|[ivxlcdm]+\.)\s+", re.IGNORECASE)

# Monospace font name fragments (case-insensitive)
_MONO_FONTS = frozenset(
    ["mono", "courier", "consolas", "inconsolata", "sourcecodepro", "firacode", "hack"]
)

# Characters of extracted text below which a page is considered "image-only"
_MIN_TEXT_CHARS_FOR_NATIVE = 30


def _is_monospace(font_name: str) -> bool:
    name_lower = font_name.lower().replace(" ", "").replace("-", "")
    return any(keyword in name_lower for keyword in _MONO_FONTS)


def _body_font_size(all_sizes: list[float]) -> float:
    """Estimate the body/paragraph font size as the statistical mode."""
    if not all_sizes:
        return 12.0
    from statistics import mode as _mode

    try:
        # Round to 1 decimal to avoid float noise
        rounded = [round(s, 1) for s in all_sizes]
        return _mode(rounded)
    except Exception:
        return sorted(all_sizes)[len(all_sizes) // 2]  # median fallback


def _classify_heading(font_size: float, body_size: float) -> Optional[BlockType]:
    """Return a HEADING block type if the font size ratio qualifies."""
    if body_size == 0:
        return None
    ratio = font_size / body_size
    if ratio >= 1.8:
        return BlockType.HEADING_1
    if ratio >= 1.4:
        return BlockType.HEADING_2
    if ratio >= 1.15:
        return BlockType.HEADING_3
    return None


def _is_list_item(text: str) -> bool:
    return bool(_BULLET_RE.match(text) or _ORDERED_RE.match(text))


# ---------------------------------------------------------------------------
# PDFExtractor
# ---------------------------------------------------------------------------


class PDFExtractor:
    """Extracts structured content from native-text PDF files using PyMuPDF.

    Args:
        pdf_path: Path to the source PDF.
    """

    def __init__(self, pdf_path: Path) -> None:
        self._path = pdf_path
        self._doc: Optional[fitz.Document] = None

    # ------------------------------------------------------------------
    # Context manager support
    # ------------------------------------------------------------------

    def __enter__(self) -> "PDFExtractor":
        try:
            self._doc = fitz.open(str(self._path))
        except Exception as exc:
            raise RuntimeError(
                f"Failed to open PDF '{self._path}': {exc}"
            ) from exc
        if self._doc.is_encrypted:
            raise ValueError(f"PDF '{self._path}' is password-protected.")
        logger.debug(
            "Opened PDF '%s' — %d page(s)",
            self._path.name,
            len(self._doc),
        )
        return self

    def __exit__(self, *_: object) -> None:
        if self._doc:
            self._doc.close()
            self._doc = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def page_count(self) -> int:
        """Total number of pages in the document."""
        if not self._doc:
            raise RuntimeError("PDFExtractor not opened. Use as a context manager.")
        return len(self._doc)

    def extract_pages(
        self,
        page_indices: Optional[list[int]] = None,
    ) -> Iterator[PageContent]:
        """Yield :class:`PageContent` for each requested page.

        Args:
            page_indices: 0-indexed page numbers to process.  ``None`` means all.

        Yields:
            :class:`PageContent` objects, one per page.
        """
        if not self._doc:
            raise RuntimeError("PDFExtractor not opened. Use as a context manager.")

        indices = page_indices if page_indices is not None else range(len(self._doc))

        for idx in indices:
            page = self._doc[idx]
            yield self._process_page(page, page_number=idx + 1)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _process_page(self, page: fitz.Page, page_number: int) -> PageContent:
        """Extract and classify all blocks from a single page."""
        # Use the detailed dict to get span-level font info
        page_dict = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)
        raw_page_text = page.get_text("text").strip()

        # Detect image-only pages (no meaningful text layer)
        if len(raw_page_text) < _MIN_TEXT_CHARS_FOR_NATIVE:
            logger.debug("Page %d: insufficient text (%d chars) — marking as image-only.",
                         page_number, len(raw_page_text))
            return PageContent(page_number=page_number, is_image_only=True)

        # First pass: collect all font sizes to determine body size
        all_sizes: list[float] = []
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:  # 0 = text block
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    if span.get("text", "").strip():
                        all_sizes.append(span["size"])

        body_size = _body_font_size(all_sizes)
        logger.debug("Page %d: body font size estimated at %.1f pt", page_number, body_size)

        # Second pass: classify blocks
        content_blocks: list[ContentBlock] = []
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            cb = self._classify_block(block, body_size, page_number)
            if cb is not None:
                content_blocks.append(cb)

        return PageContent(page_number=page_number, blocks=content_blocks)

    def _classify_block(
        self,
        block: dict,
        body_size: float,
        page_number: int,
    ) -> Optional[ContentBlock]:
        """Classify a fitz text block into a :class:`ContentBlock`."""
        lines = block.get("lines", [])
        if not lines:
            return None

        # Aggregate spans across all lines in the block
        all_spans: list[TextSpan] = []
        block_texts: list[str] = []
        dominant_size: float = 0.0
        dominant_bold: bool = False

        for line in lines:
            for span in line.get("spans", []):
                raw = span.get("text", "")
                if not raw.strip():
                    if raw:  # preserve spaces within text
                        all_spans.append(TextSpan(text=raw, font_size=span.get("size", 0)))
                    continue

                size = span.get("size", 0.0)
                flags = span.get("flags", 0)
                font_name = span.get("font", "")

                is_bold = bool(flags & 2**4)   # fitz bold flag (bit 4)
                is_italic = bool(flags & 2**1)  # fitz italic flag (bit 1)
                is_mono = _is_monospace(font_name)

                ts = TextSpan(
                    text=raw,
                    bold=is_bold,
                    italic=is_italic,
                    monospace=is_mono,
                    font_size=size,
                )
                all_spans.append(ts)
                block_texts.append(raw)

                if size > dominant_size:
                    dominant_size = size
                    dominant_bold = is_bold

        raw_text = "".join(block_texts).strip()
        if not raw_text:
            return None

        bbox = tuple(block.get("bbox", (0, 0, 0, 0)))

        # --- Classification logic ---

        # All spans monospace → code block
        non_space_spans = [s for s in all_spans if s.text.strip()]
        if non_space_spans and all(s.monospace for s in non_space_spans):
            return ContentBlock(
                block_type=BlockType.CODE_BLOCK,
                spans=all_spans,
                raw_text=raw_text,
                page_number=page_number,
                bbox=bbox,
            )

        # Check for list item
        if _is_list_item(raw_text):
            return ContentBlock(
                block_type=BlockType.LIST_ITEM,
                spans=all_spans,
                raw_text=raw_text,
                page_number=page_number,
                bbox=bbox,
            )

        # Check for heading via font-size ratio
        heading_type = _classify_heading(dominant_size, body_size)
        if heading_type is None:
            # Promote to H2 only if ALL non-space spans are bold (pure heading).
            # Mixed bold+normal lines (e.g. "Role: Trainee SWE") are label+value
            # paragraphs — they must NOT become headings.
            all_bold = non_space_spans and all(s.bold for s in non_space_spans)
            has_label_pattern = ":" in raw_text and not raw_text.endswith(":")
            if all_bold and not has_label_pattern and len(raw_text) < 120:
                heading_type = BlockType.HEADING_2

        if heading_type is not None:
            return ContentBlock(
                block_type=heading_type,
                spans=all_spans,
                raw_text=raw_text,
                page_number=page_number,
                bbox=bbox,
            )

        # Default: paragraph
        return ContentBlock(
            block_type=BlockType.PARAGRAPH,
            spans=all_spans,
            raw_text=raw_text,
            page_number=page_number,
            bbox=bbox,
        )
