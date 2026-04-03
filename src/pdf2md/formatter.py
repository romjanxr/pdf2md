"""
formatter.py — Assembles structured content into a Markdown document.

Responsibilities:
    - Convert :class:`ContentBlock` objects → Markdown strings
    - Render inline formatting (bold, italic) from span metadata
    - Merge OCR-derived blocks and table Markdown into the output
    - Post-process the assembled document (deduplicate blank lines, etc.)
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from pdf2md.extractor import BlockType, ContentBlock, PageContent, TextSpan
from pdf2md.ocr import OCRBlock
from pdf2md.table_extractor import ExtractedTable, table_to_markdown

logger = logging.getLogger("pdf2md.formatter")

# ---------------------------------------------------------------------------
# Heading prefix map
# ---------------------------------------------------------------------------

_HEADING_PREFIX: dict[BlockType, str] = {
    BlockType.HEADING_1: "# ",
    BlockType.HEADING_2: "## ",
    BlockType.HEADING_3: "### ",
}

# Strip bold/italic markers from a string (for clean heading text)
_INLINE_FORMAT_RE = re.compile(r"\*{1,3}|_{1,3}")


def _strip_inline_formatting(text: str) -> str:
    """Remove ``**bold**`` / ``_italic_`` markers from a string."""
    return _INLINE_FORMAT_RE.sub("", text).strip()

# ---------------------------------------------------------------------------
# Concatenated numbered-list detector
# ---------------------------------------------------------------------------
# Some PDFs encode ordered list items as a single fused text block with no
# whitespace between them, e.g.:
#   "1Accept a PDF file as input2Extract content3Convert into structured Markdown"
# The pattern is: digit(s) immediately followed by an uppercase letter.

_CONCAT_LIST_SPLIT_RE = re.compile(
    r"(\d+)([A-Z][^0-9]*?)(?=\d+[A-Z]|$)"
)
_CONCAT_LIST_DETECT_RE = re.compile(r"^\d+[A-Z]")


def _split_concatenated_list(text: str) -> Optional[list[str]]:
    """Detect and split a fused numbered-list string into individual items.

    Returns a list of ``"N. item text"`` strings if the pattern is detected
    with at least 2 items, otherwise returns ``None``.

    Args:
        text: The candidate text block, e.g.
            ``"1Accept a PDF file2Extract content3Convert to Markdown"``

    Returns:
        List of formatted item strings, or ``None`` if not a concatenated list.
    """
    if not _CONCAT_LIST_DETECT_RE.match(text):
        return None
    matches = _CONCAT_LIST_SPLIT_RE.findall(text)
    if len(matches) < 2:
        return None
    return [f"{num}. {content.strip()}" for num, content in matches if content.strip()]

# ---------------------------------------------------------------------------
# MarkdownFormatter
# ---------------------------------------------------------------------------


class MarkdownFormatter:
    """Converts structured page content into a Markdown string.

    Usage::

        formatter = MarkdownFormatter()
        md = formatter.format(pages, tables=tables)
    """

    def __init__(self, include_page_breaks: bool = False) -> None:
        self._include_page_breaks = include_page_breaks

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def format(
        self,
        pages: list[PageContent],
        tables: Optional[list[ExtractedTable]] = None,
        ocr_blocks_by_page: Optional[dict[int, list[OCRBlock]]] = None,
    ) -> str:
        """Build the full Markdown document from all extracted content.

        Args:
            pages: Ordered list of :class:`PageContent` from the extractor.
            tables: All detected tables from the table extractor (optional).
            ocr_blocks_by_page: OCR-derived blocks keyed by 1-indexed page number.

        Returns:
            A cleaned Markdown string ready for saving.
        """
        # Index tables by page number for O(1) lookup
        tables_by_page: dict[int, list[ExtractedTable]] = {}
        if tables:
            for tbl in tables:
                tables_by_page.setdefault(tbl.page_number, []).append(tbl)


        # Build a set of raw text snippets that belong to detected tables so we
        # can suppress duplicate paragraph blocks that repeat table cell content.
        table_cell_texts: set[str] = set()
        if tables:
            for tbl in tables:
                for row in tbl.rows:
                    for cell in row:
                        cell_stripped = cell.strip()
                        if cell_stripped:
                            table_cell_texts.add(cell_stripped.lower())

        parts: list[str] = []

        for page in pages:
            page_parts: list[str] = []

            if self._include_page_breaks and page.page_number > 1:
                page_parts.append(f"\n---\n*Page {page.page_number}*\n")

            if page.is_image_only:
                # Render OCR blocks if available
                ocr_blocks = (ocr_blocks_by_page or {}).get(page.page_number, [])
                if ocr_blocks:
                    logger.debug(
                        "Page %d: rendering %d OCR block(s).",
                        page.page_number,
                        len(ocr_blocks),
                    )
                    for block in ocr_blocks:
                        page_parts.append(self._render_ocr_block(block))
                else:
                    page_parts.append(
                        f"> ⚠️ Page {page.page_number}: image-only — "
                        "OCR not available or produced no output.\n"
                    )
            else:
                page_has_table = page.page_number in tables_by_page
                for block in page.blocks:
                    rendered = self._render_block(
                        block,
                        table_cell_texts=table_cell_texts if page_has_table else None,
                    )
                    if rendered:
                        page_parts.append(rendered)

            # Insert tables at the START of the page's content so that a table
            # appearing at the top of page N flows directly after the last
            # heading on page N-1 (e.g. "Evaluation Criteria" on page 1 → table
            # on page 2 appears before "Bonus Points", not after "Note").
            table_parts: list[str] = []
            for tbl in tables_by_page.get(page.page_number, []):
                md_table = table_to_markdown(tbl)
                if md_table:
                    table_parts.append(md_table)

            all_parts = table_parts + page_parts
            if all_parts:
                parts.append("\n\n".join(p for p in all_parts if p))

        raw_md = "\n\n".join(parts)
        return self._post_process(raw_md)

    # ------------------------------------------------------------------
    # Block renderers
    # ------------------------------------------------------------------

    def _render_block(
        self,
        block: ContentBlock,
        table_cell_texts: Optional[set[str]] = None,
    ) -> str:
        """Render a single native :class:`ContentBlock` to Markdown.

        Args:
            block: The content block to render.
            table_cell_texts: Set of lowercased cell strings from tables on
                this page. If the block's raw text matches table data, the
                block is suppressed (returns empty string) to avoid duplication.
        """
        inline = self._render_spans(block.spans) or block.raw_text

        # Strip trailing whitespace from the inline text
        inline = inline.strip()
        if not inline:
            return ""

        # --- Table deduplication ---
        # Suppress paragraph/heading blocks whose text is entirely composed of
        # fused table cell content (e.g. "CriteriaWeight", "Code Quality25%").
        if table_cell_texts:
            plain = _strip_inline_formatting(inline).lower()
            # Check if every word-chunk of the plain text appears in table cells
            if _is_table_duplicate(plain, table_cell_texts):
                logger.debug(
                    "Page %d: suppressing block that duplicates table data: %r",
                    block.page_number,
                    inline[:60],
                )
                return ""

        # --- Concatenated numbered list detection (PDF encoding artefact) ---
        plain_text = re.sub(r"\*+", "", inline).strip()  # strip bold markers first
        split_items = _split_concatenated_list(plain_text)
        if split_items:
            logger.debug(
                "Page %d: split concatenated list into %d item(s).",
                block.page_number,
                len(split_items),
            )
            return "\n".join(split_items)

        btype = block.block_type

        if btype in _HEADING_PREFIX:
            # Strip any bold/italic markers from heading text — headings get
            # their visual prominence from the `#` prefix, not from `**...**`.
            clean_heading = _strip_markdown_prefix(
                _strip_inline_formatting(inline)
            )
            return _HEADING_PREFIX[btype] + clean_heading

        if btype == BlockType.CODE_BLOCK:
            return f"```\n{inline}\n```"

        if btype == BlockType.LIST_ITEM:
            return self._format_list_item(inline)

        # PARAGRAPH
        return inline

    def _render_ocr_block(self, block: OCRBlock) -> str:
        """Render an :class:`OCRBlock` (from the OCR fallback) to Markdown."""
        text = block.text.strip()
        if not text:
            return ""

        if block.kind == "heading":
            prefix = "#" * block.level + " "
            return prefix + text

        if block.kind == "list_item":
            return self._format_list_item(text)

        if block.kind == "code":
            return f"```\n{text}\n```"

        return text  # paragraph

    # ------------------------------------------------------------------
    # Inline span formatting
    # ------------------------------------------------------------------

    def _render_spans(self, spans: list[TextSpan]) -> str:
        """Join spans together, applying bold/italic Markdown decorators."""
        parts: list[str] = []
        for span in spans:
            text = span.text
            if not text:
                continue
            stripped = text.strip()
            if not stripped:
                parts.append(text)  # preserve whitespace spans
                continue

            # Apply formatting only to the non-whitespace portion
            leading_ws = text[: len(text) - len(text.lstrip())]
            trailing_ws = text[len(text.rstrip()) :]

            formatted = stripped
            # Bold takes precedence over italic for the wrapping order
            if span.bold and span.italic:
                formatted = f"***{formatted}***"
            elif span.bold:
                formatted = f"**{formatted}**"
            elif span.italic:
                formatted = f"_{formatted}_"

            parts.append(leading_ws + formatted + trailing_ws)

        return "".join(parts)

    # ------------------------------------------------------------------
    # List helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _format_list_item(text: str) -> str:
        """Normalise a list item to use a ``-`` prefix."""
        # Strip known bullet characters and rewrite as `- `
        clean = re.sub(
            r"^[\u2022\u2023\u25E6\u2043\u2219\-\*\+\•]\s+", "", text
        ).strip()
        # Ordered list: keep the number
        m = re.match(r"^(\d+[\.\)])\s+(.+)$", text)
        if m:
            return f"{m.group(1)} {m.group(2).strip()}"
        return f"- {clean}"

    # ------------------------------------------------------------------
    # Post-processing
    # ------------------------------------------------------------------

    @staticmethod
    def _post_process(md: str) -> str:
        """Clean up the assembled Markdown string.

        - Collapses 3+ consecutive blank lines to 2
        - Strips trailing whitespace from every line
        - Fixes missing space after commas (PDF text-extraction artefact)
        - Ensures the document ends with a single newline
        """
        # Fix missing space after comma: "files,structure" → "files, structure"
        md = re.sub(r",(?=[^\s\d])", ", ", md)

        # Strip trailing spaces per line
        lines = [line.rstrip() for line in md.splitlines()]
        # Collapse excessive blank lines
        result: list[str] = []
        blank_count = 0
        for line in lines:
            if line == "":
                blank_count += 1
                if blank_count <= 2:
                    result.append(line)
            else:
                blank_count = 0
                result.append(line)

        cleaned = "\n".join(result).strip()
        return cleaned + "\n"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _strip_markdown_prefix(text: str) -> str:
    """Remove any pre-existing ``#`` heading markers from extracted text."""
    return re.sub(r"^#+\s*", "", text).strip()


def _is_table_duplicate(plain_text: str, table_cell_texts: set[str]) -> bool:
    """Return True if ``plain_text`` appears to be a fused concatenation of
    table cell values — meaning it's a duplicate of content already rendered
    as a proper Markdown table.

    Strategy: split the plain text into chunks by trying every cell value as a
    separator. If we can account for ≥ 80% of the characters this way, the
    block is a duplicate.

    Args:
        plain_text: Lowercased, formatting-stripped block text.
        table_cell_texts: Set of lowercased cell strings from detected tables.

    Returns:
        True if the block is a table duplicate, False otherwise.
    """
    if not plain_text or not table_cell_texts:
        return False

    remaining = plain_text
    matched_chars = 0
    # Sort by length descending to match longer cells first (greedy)
    for cell in sorted(table_cell_texts, key=len, reverse=True):
        if not cell:
            continue
        while cell in remaining:
            matched_chars += len(cell)
            remaining = remaining.replace(cell, "", 1)

    # Strip whitespace from remaining to count unmatched non-space chars
    unmatched = remaining.replace(" ", "")
    total_non_space = len(plain_text.replace(" ", ""))
    if total_non_space == 0:
        return False

    coverage = matched_chars / (matched_chars + len(unmatched)) if (matched_chars + len(unmatched)) > 0 else 0
    return coverage >= 0.75
