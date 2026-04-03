"""
tests/test_utils.py — Unit tests for utility helpers.
"""

import pytest
from pdf2md.utils import parse_page_range, resolve_output_path
from pathlib import Path


class TestParsePageRange:
    def test_single_page(self):
        assert parse_page_range("1", 10) == [0]

    def test_range(self):
        assert parse_page_range("2-4", 10) == [1, 2, 3]

    def test_mixed(self):
        result = parse_page_range("1,3-5,8", 10)
        assert result == [0, 2, 3, 4, 7]

    def test_full_document(self):
        assert parse_page_range("1-5", 5) == [0, 1, 2, 3, 4]

    def test_out_of_range_raises(self):
        with pytest.raises(ValueError, match="out of bounds"):
            parse_page_range("1-20", 5)

    def test_invalid_spec_raises(self):
        with pytest.raises(ValueError):
            parse_page_range("abc", 10)

    def test_zero_page_raises(self):
        with pytest.raises(ValueError):
            parse_page_range("0", 10)

    def test_deduplication(self):
        result = parse_page_range("1-3,2-4", 10)
        assert result == sorted(set(result))


class TestResolveOutputPath:
    def test_auto_derive(self):
        inp = Path("/tmp/document.pdf")
        result = resolve_output_path(inp, None)
        assert result == Path("/tmp/document.md")

    def test_explicit_output(self):
        inp = Path("/tmp/document.pdf")
        out = Path("/tmp/out.md")
        assert resolve_output_path(inp, out) == out

    def test_explicit_output_no_extension(self):
        inp = Path("/tmp/document.pdf")
        out = Path("/tmp/out.txt")
        # Should replace extension with .md
        result = resolve_output_path(inp, out)
        assert result.suffix == ".md"
