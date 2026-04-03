"""
tests/test_ocr.py — Unit tests for the OCR module helpers.
"""

import pytest
from pdf2md.ocr import OCRBlock, parse_ocr_text


class TestParseOCRText:
    def test_empty_string(self):
        result = parse_ocr_text("")
        assert result == []

    def test_plain_paragraph(self):
        text = "This is a simple paragraph.\nIt continues here."
        blocks = parse_ocr_text(text)
        assert len(blocks) == 1
        assert blocks[0].kind == "paragraph"
        assert "simple paragraph" in blocks[0].text

    def test_bullet_list_detection(self):
        text = "- First item\n- Second item\n- Third item"
        blocks = parse_ocr_text(text)
        assert all(b.kind == "list_item" for b in blocks)
        assert len(blocks) == 3

    def test_allcaps_heading(self):
        text = "INTRODUCTION\n\nSome text follows."
        blocks = parse_ocr_text(text)
        headings = [b for b in blocks if b.kind == "heading"]
        assert len(headings) == 1
        assert "Introduction" in headings[0].text  # title-cased

    def test_multiple_paragraphs(self):
        text = "First paragraph.\n\nSecond paragraph.\n\nThird paragraph."
        blocks = parse_ocr_text(text)
        assert len(blocks) == 3
        assert all(b.kind == "paragraph" for b in blocks)

    def test_ordered_list(self):
        text = "1. Item one\n2. Item two"
        blocks = parse_ocr_text(text)
        assert all(b.kind == "list_item" for b in blocks)

    def test_blank_lines_ignored(self):
        text = "\n\n\nOnly this.\n\n\n"
        blocks = parse_ocr_text(text)
        assert len(blocks) == 1


class TestOCRBlock:
    def test_default_level(self):
        block = OCRBlock(kind="heading", text="Test")
        assert block.level == 1

    def test_custom_level(self):
        block = OCRBlock(kind="heading", text="Sub", level=2)
        assert block.level == 2
