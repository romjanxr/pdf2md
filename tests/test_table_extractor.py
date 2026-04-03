"""
tests/test_table_extractor.py — Unit tests for table extractor helpers.
"""

import pytest
from pdf2md.table_extractor import ExtractedTable, _clean_table, table_to_markdown


class TestCleanTable:
    def test_removes_none_cells(self):
        raw = [["A", None, "C"], [None, "B", None]]
        result = _clean_table(raw)
        assert result[0] == ["A", "", "C"]
        assert result[1] == ["", "B", ""]

    def test_removes_completely_empty_rows(self):
        raw = [["A", "B"], [None, None], ["C", "D"]]
        result = _clean_table(raw)
        assert len(result) == 2

    def test_strips_whitespace(self):
        raw = [["  hello  ", " world "]]
        result = _clean_table(raw)
        assert result[0] == ["hello", "world"]

    def test_empty_input(self):
        assert _clean_table([]) == []


class TestTableToMarkdown:
    def test_basic_table(self):
        table = ExtractedTable(
            page_number=1,
            rows=[["Name", "Score"], ["Alice", "95"], ["Bob", "87"]],
        )
        md = table_to_markdown(table)
        lines = md.strip().splitlines()
        assert lines[0] == "| Name | Score |"
        assert lines[1] == "| --- | --- |"
        assert "| Alice | 95 |" in lines
        assert "| Bob | 87 |" in lines

    def test_empty_table_returns_empty(self):
        table = ExtractedTable(page_number=1, rows=[])
        assert table_to_markdown(table) == ""

    def test_pipe_escaped_in_cell(self):
        table = ExtractedTable(
            page_number=1,
            rows=[["A|B", "C"], ["x", "y"]],
        )
        md = table_to_markdown(table)
        assert "A\\|B" in md

    def test_unequal_row_lengths_normalised(self):
        table = ExtractedTable(
            page_number=1,
            rows=[["A", "B", "C"], ["x", "y"]],  # second row missing one col
        )
        md = table_to_markdown(table)
        # Should not raise and should produce valid table
        assert "| A | B | C |" in md

    def test_newline_in_cell_escaped(self):
        table = ExtractedTable(
            page_number=1,
            rows=[["Line1\nLine2", "B"], ["x", "y"]],
        )
        md = table_to_markdown(table)
        assert "\n" not in md.split("|")[1]  # cell value should have no newline
