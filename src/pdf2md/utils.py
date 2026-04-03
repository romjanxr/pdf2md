"""
utils.py — Shared utilities: logging setup, file I/O helpers, page-range parser.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional

from rich.logging import RichHandler

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def setup_logging(verbose: bool = False) -> logging.Logger:
    """Configure application-wide logging using Rich for coloured output.

    Args:
        verbose: If True, sets level to DEBUG; otherwise INFO.

    Returns:
        The root ``pdf2md`` logger instance.
    """
    level = logging.DEBUG if verbose else logging.INFO

    logging.basicConfig(
        level=level,
        format="%(message)s",
        datefmt="[%X]",
        handlers=[
            RichHandler(
                rich_tracebacks=True,
                markup=True,
                show_path=False,
            )
        ],
    )

    logger = logging.getLogger("pdf2md")
    logger.setLevel(level)
    return logger


# ---------------------------------------------------------------------------
# File helpers
# ---------------------------------------------------------------------------

def validate_input_path(path: Path) -> None:
    """Validate that the input PDF exists and is readable.

    Args:
        path: Path to the source PDF file.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file is not a PDF.
    """
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")
    if not path.is_file():
        raise ValueError(f"Input path is not a file: {path}")
    if path.suffix.lower() != ".pdf":
        raise ValueError(f"Expected a .pdf file, got: {path.suffix!r}")


def resolve_output_path(input_path: Path, output_path: Optional[Path]) -> Path:
    """Derive the output Markdown path if not explicitly provided.

    Args:
        input_path: Source PDF path.
        output_path: Explicit output path, or None to auto-derive.

    Returns:
        Resolved output ``Path`` with ``.md`` extension.
    """
    if output_path is not None:
        return output_path.with_suffix(".md") if output_path.suffix != ".md" else output_path
    return input_path.with_suffix(".md")


def write_markdown(content: str, output_path: Path) -> None:
    """Write Markdown content to the output file, creating parent dirs as needed.

    Args:
        content: The Markdown string to write.
        output_path: Destination file path.

    Raises:
        IOError: If the file cannot be written.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")


# ---------------------------------------------------------------------------
# Page-range parser
# ---------------------------------------------------------------------------

def parse_page_range(spec: str, total_pages: int) -> list[int]:
    """Parse a page range string into a list of 0-indexed page numbers.

    Supports comma-separated values and dash-separated ranges, e.g.
    ``"1-3,5,7-9"`` → ``[0, 1, 2, 4, 6, 7, 8]`` (0-indexed).

    Args:
        spec: Human-readable 1-indexed page specification.
        total_pages: Total number of pages in the document.

    Returns:
        Sorted list of unique 0-indexed page numbers.

    Raises:
        ValueError: If the spec is malformed or out of range.
    """
    pages: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            bounds = part.split("-", 1)
            try:
                start, end = int(bounds[0]), int(bounds[1])
            except ValueError:
                raise ValueError(f"Invalid page range segment: {part!r}")
            if start < 1 or end > total_pages or start > end:
                raise ValueError(
                    f"Page range {part!r} is out of bounds "
                    f"(document has {total_pages} pages)."
                )
            pages.update(range(start - 1, end))
        else:
            try:
                p = int(part)
            except ValueError:
                raise ValueError(f"Invalid page number: {part!r}")
            if p < 1 or p > total_pages:
                raise ValueError(
                    f"Page {p} is out of bounds (document has {total_pages} pages)."
                )
            pages.add(p - 1)
    return sorted(pages)
