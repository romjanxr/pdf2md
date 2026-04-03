"""
tests/test_formatter.py — Unit tests for the Markdown formatter.
"""

import pytest
from pdf2md.extractor import BlockType, ContentBlock, PageContent, TextSpan
from pdf2md.formatter import MarkdownFormatter, _strip_markdown_prefix, _split_concatenated_list
from pdf2md.table_extractor import ExtractedTable


class TestSplitConcatenatedList:
    def test_detects_fused_list(self):
        text = "1Accept a PDF file as input2Extract content3Convert into structured Markdown"
        result = _split_concatenated_list(text)
        assert result is not None
        assert len(result) == 3
        assert result[0] == "1. Accept a PDF file as input"
        assert result[1] == "2. Extract content"
        assert result[2] == "3. Convert into structured Markdown"

    def test_returns_none_for_plain_text(self):
        assert _split_concatenated_list("Just a normal paragraph.") is None

    def test_returns_none_for_single_item(self):
        # Only one number+uppercase → not a list, don't split
        assert _split_concatenated_list("1Accept a file") is None

    def test_two_items(self):
        result = _split_concatenated_list("1First item2Second item")
        assert result == ["1. First item", "2. Second item"]

    def test_render_block_splits_fused_list(self):
        """Integration: a HEADING block with fused list text renders as list items."""
        span = TextSpan(text="1Accept a PDF file2Extract content3Convert to Markdown")
        block = ContentBlock(
            block_type=BlockType.HEADING_3,
            spans=[span],
            raw_text="1Accept a PDF file2Extract content3Convert to Markdown",
            page_number=1,
        )
        fmt = MarkdownFormatter()
        page = PageContent(page_number=1, blocks=[block])
        md = fmt.format([page])
        assert "1. Accept a PDF file" in md
        assert "2. Extract content" in md
        assert "3. Convert to Markdown" in md
        assert "###" not in md  # should NOT be rendered as a heading



def _make_block(
    block_type: BlockType,
    text: str,
    bold: bool = False,
    italic: bool = False,
) -> ContentBlock:
    span = TextSpan(text=text, bold=bold, italic=italic)
    return ContentBlock(block_type=block_type, spans=[span], raw_text=text, page_number=1)


def _make_page(*blocks: ContentBlock) -> PageContent:
    return PageContent(page_number=1, blocks=list(blocks))


class TestHeadingRendering:
    def test_h1(self):
        block = _make_block(BlockType.HEADING_1, "Introduction")
        fmt = MarkdownFormatter()
        md = fmt.format([_make_page(block)])
        assert "# Introduction" in md

    def test_h2(self):
        block = _make_block(BlockType.HEADING_2, "Overview")
        fmt = MarkdownFormatter()
        md = fmt.format([_make_page(block)])
        assert "## Overview" in md

    def test_h3(self):
        block = _make_block(BlockType.HEADING_3, "Details")
        fmt = MarkdownFormatter()
        md = fmt.format([_make_page(block)])
        assert "### Details" in md


class TestParagraphRendering:
    def test_plain_paragraph(self):
        block = _make_block(BlockType.PARAGRAPH, "Hello, World!")
        fmt = MarkdownFormatter()
        md = fmt.format([_make_page(block)])
        assert "Hello, World!" in md

    def test_bold_span(self):
        block = _make_block(BlockType.PARAGRAPH, "Important", bold=True)
        fmt = MarkdownFormatter()
        md = fmt.format([_make_page(block)])
        assert "**Important**" in md

    def test_italic_span(self):
        block = _make_block(BlockType.PARAGRAPH, "Emphasis", italic=True)
        fmt = MarkdownFormatter()
        md = fmt.format([_make_page(block)])
        assert "_Emphasis_" in md


class TestListRendering:
    def test_bullet_item(self):
        block = _make_block(BlockType.LIST_ITEM, "• First item")
        fmt = MarkdownFormatter()
        md = fmt.format([_make_page(block)])
        assert "- First item" in md

    def test_ordered_item(self):
        block = _make_block(BlockType.LIST_ITEM, "1. First item")
        fmt = MarkdownFormatter()
        md = fmt.format([_make_page(block)])
        assert "1." in md


class TestCodeBlockRendering:
    def test_code_block(self):
        block = _make_block(BlockType.CODE_BLOCK, "print('hello')")
        fmt = MarkdownFormatter()
        md = fmt.format([_make_page(block)])
        assert "```" in md
        assert "print('hello')" in md


class TestTableRendering:
    def test_simple_table(self):
        table = ExtractedTable(
            page_number=1,
            rows=[["Name", "Age"], ["Alice", "30"], ["Bob", "25"]],
        )
        fmt = MarkdownFormatter()
        page = PageContent(page_number=1, blocks=[])
        md = fmt.format([page], tables=[table])
        assert "| Name | Age |" in md
        assert "| --- | --- |" in md
        assert "| Alice | 30 |" in md

    def test_table_with_pipe_in_cell(self):
        table = ExtractedTable(
            page_number=1,
            rows=[["A|B", "C"], ["x", "y"]],
        )
        fmt = MarkdownFormatter()
        page = PageContent(page_number=1, blocks=[])
        md = fmt.format([page], tables=[table])
        assert "A\\|B" in md


class TestPostProcessing:
    def test_excessive_blank_lines_collapsed(self):
        block1 = _make_block(BlockType.PARAGRAPH, "A")
        block2 = _make_block(BlockType.PARAGRAPH, "B")
        fmt = MarkdownFormatter()
        md = fmt.format([_make_page(block1, block2)])
        # Should not have more than 2 consecutive blank lines
        assert "\n\n\n" not in md

    def test_trailing_newline(self):
        block = _make_block(BlockType.PARAGRAPH, "Test")
        fmt = MarkdownFormatter()
        md = fmt.format([_make_page(block)])
        assert md.endswith("\n")


class TestHelpers:
    def test_strip_markdown_prefix(self):
        assert _strip_markdown_prefix("## Hello") == "Hello"
        assert _strip_markdown_prefix("# Title") == "Title"
        assert _strip_markdown_prefix("No prefix") == "No prefix"
