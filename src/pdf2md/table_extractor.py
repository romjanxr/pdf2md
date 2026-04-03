"""
table_extractor.py — Table detection and Markdown pipe-table generation.

Uses pdfplumber which offers robust table-cell detection via lattice and
stream strategies, complementing PyMuPDF's text-flow extraction.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Optional

logger = logging.getLogger("pdf2md.table_extractor")

try:
    import pdfplumber

    _PDFPLUMBER_AVAILABLE = True
except ImportError:
    pdfplumber = None  # type: ignore[assignment]
    _PDFPLUMBER_AVAILABLE = False


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class ExtractedTable:
    """A single table found on a PDF page."""

    page_number: int        # 1-indexed
    rows: list[list[str]]   # row-major; first row assumed header if non-empty
    bbox: tuple[float, float, float, float] = field(default=(0.0, 0.0, 0.0, 0.0))


# ---------------------------------------------------------------------------
# Extractor
# ---------------------------------------------------------------------------


class TableExtractor:
    """Detects and extracts tables from a PDF using pdfplumber.

    Args:
        pdf_path: Path to the source PDF.
    """

    def __init__(self, pdf_path: Path) -> None:
        self._path = pdf_path
        self._pdf: Optional[object] = None  # pdfplumber.PDF

    def __enter__(self) -> "TableExtractor":
        if not _PDFPLUMBER_AVAILABLE:
            logger.warning(
                "pdfplumber is not installed; table extraction will be skipped. "
                "Install with: pip install pdfplumber"
            )
            return self
        try:
            self._pdf = pdfplumber.open(str(self._path))
        except Exception as exc:
            logger.error("TableExtractor: failed to open PDF — %s", exc)
            self._pdf = None
        return self

    def __exit__(self, *_: object) -> None:
        if self._pdf is not None:
            try:
                self._pdf.close()
            except Exception:
                pass
            self._pdf = None

    def extract_tables(
        self,
        page_indices: Optional[list[int]] = None,
    ) -> Iterator[ExtractedTable]:
        """Yield all tables found across the requested pages.

        Args:
            page_indices: 0-indexed page numbers. ``None`` means all pages.

        Yields:
            :class:`ExtractedTable` for each detected table.
        """
        if not _PDFPLUMBER_AVAILABLE or self._pdf is None:
            return

        pages = self._pdf.pages
        indices = page_indices if page_indices is not None else range(len(pages))

        for idx in indices:
            if idx >= len(pages):
                continue
            page = pages[idx]
            page_number = idx + 1
            try:
                tables = page.extract_tables()
                for table in tables:
                    if not table:
                        continue
                    cleaned = _clean_table(table)
                    if cleaned:
                        et = ExtractedTable(
                            page_number=page_number,
                            rows=cleaned,
                        )
                        logger.debug(
                            "Page %d: found table with %d row(s) × %d col(s)",
                            page_number,
                            len(cleaned),
                            max(len(r) for r in cleaned),
                        )
                        yield et
            except Exception as exc:
                logger.warning("Page %d: table extraction error — %s", page_number, exc)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _clean_table(raw: list[list[Optional[str]]]) -> list[list[str]]:
    """Normalise pdfplumber raw table data: replace None → "", strip whitespace."""
    cleaned: list[list[str]] = []
    for row in raw:
        if row is None:
            continue
        cleaned_row = [str(cell).strip() if cell is not None else "" for cell in row]
        # Skip completely empty rows
        if any(c for c in cleaned_row):
            cleaned.append(cleaned_row)
    return cleaned


def table_to_markdown(table: ExtractedTable) -> str:
    """Convert an :class:`ExtractedTable` into a GFM pipe-table string.

    The first row is treated as the header row.

    Args:
        table: The extracted table to convert.

    Returns:
        A Markdown pipe-table string.
    """
    if not table.rows:
        return ""

    rows = table.rows
    # Normalise column count across all rows
    col_count = max(len(r) for r in rows)
    normalised = [r + [""] * (col_count - len(r)) for r in rows]

    header = normalised[0]
    data_rows = normalised[1:]

    def _escape(cell: str) -> str:
        return cell.replace("|", "\\|").replace("\n", " ")

    header_line = "| " + " | ".join(_escape(h) for h in header) + " |"
    separator = "| " + " | ".join("---" for _ in header) + " |"
    data_lines = [
        "| " + " | ".join(_escape(c) for c in row) + " |"
        for row in data_rows
    ]

    return "\n".join([header_line, separator] + data_lines)
