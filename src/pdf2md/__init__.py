"""
pdf2md — CPU-based PDF to Markdown converter.

Public API:
    convert_pdf(input_path, output_path, ...)
"""

from pdf2md.extractor import PDFExtractor
from pdf2md.formatter import MarkdownFormatter

__version__ = "1.0.0"
__all__ = ["PDFExtractor", "MarkdownFormatter"]
