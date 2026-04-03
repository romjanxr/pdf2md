# pdf2md — CPU-Based PDF to Markdown Converter

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://python.org)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)

A **production-ready**, CPU-only, open-source CLI tool that converts PDF files
into clean, structured Markdown (`.md`). Handles both native text-layer PDFs
and scanned/image-based PDFs via an automatic OCR fallback.

---

## Table of Contents

1. [Features](#features)
2. [Architecture & Logic](#architecture--logic)
3. [Installation](#installation)
4. [Usage](#usage)
5. [Docker](#docker)
6. [Running Tests](#running-tests)
7. [Known Limitations](#known-limitations)
8. [Project Structure](#project-structure)

---

## Features

| Feature | Status |
|---|---|
| Heading extraction (`#`, `##`, `###`) | ✅ |
| Paragraph extraction | ✅ |
| Bullet & ordered list detection | ✅ |
| Inline bold / italic formatting | ✅ |
| Code block detection (monospace fonts) | ✅ |
| Table detection → GFM pipe tables | ✅ Bonus |
| OCR fallback for scanned/image PDFs | ✅ Bonus |
| Page range selection | ✅ |
| Rich progress output in terminal | ✅ |
| PDF metadata inspection (`info` command) | ✅ |
| Dockerfile for reproducible environments | ✅ |
| Full type hints & structured logging | ✅ |
| Unit test suite (pytest) | ✅ |
| CPU-only, no paid APIs | ✅ |

---

## Architecture & Logic

### Design Philosophy

The tool is split into **four independent, testable modules** orchestrated by the CLI layer. This separation of concerns means each component can evolve independently.

```
PDF File
   │
   ▼
[extractor.py] ──── PyMuPDF (fitz)
   │  • Opens PDF, reads span-level font metrics
   │  • Classifies blocks via font-size heuristics:
   │      font_size / body_size ≥ 1.8 → H1
   │      font_size / body_size ≥ 1.4 → H2
   │      font_size / body_size ≥ 1.15 → H3
   │  • Detects monospace fonts → CODE_BLOCK
   │  • Detects bullet/number prefixes → LIST_ITEM
   │  • Text char count < 30 → marks page as image-only
   │
   ├──── [ocr.py] ──── pytesseract + Pillow (if image-only page)
   │      • Renders page to high-res PIL Image (216 dpi)
   │      • Runs Tesseract LSTM engine (CPU only)
   │      • Post-processes with lightweight heuristics
   │        (ALL-CAPS → headings, bullet prefixes → list items)
   │
   ├──── [table_extractor.py] ──── pdfplumber
   │      • Detects table regions using lattice/stream strategies
   │      • Normalises cells (strips None, whitespace)
   │      • Converts to GFM pipe-table Markdown
   │
   └──── [formatter.py]
          • Merges all structured content (blocks + tables + OCR)
          • Renders inline spans with **bold** / _italic_ markers
          • Post-processes output (collapses blank lines, trailing newline)
          • Writes final .md file
```

### Why These Libraries?

| Library | Reason chosen |
|---|---|
| **PyMuPDF (fitz)** | The fastest, most feature-complete native PDF text extractor available in Python. Provides span-level font metadata (size, bold/italic flags, font name) essential for structural inference. CPU-only. |
| **pdfplumber** | Built on pdfminer; excels at table detection using both lattice (ruled-line) and stream (whitespace-based) strategies. Complementary to PyMuPDF. |
| **pytesseract** | The de-facto Python wrapper for the industry-standard Tesseract 4/5 OCR engine. Zero GPU dependency. |
| **Pillow** | Required for converting PyMuPDF pixmaps to PIL Images for Tesseract ingestion. |
| **typer** | Modern, Python 3.9+ compatible CLI framework built on Click with auto-generated help, rich output, and clean type-hint-driven argument parsing. |
| **rich** | Provides styled terminal output, animated progress bars, and coloured logging — essential for professional CLI UX. |

---

## Installation

### Prerequisites

- Python 3.9 or later
- (Optional, for OCR) `tesseract-ocr` system binary

```bash
# Ubuntu / Debian
sudo apt-get install tesseract-ocr tesseract-ocr-eng

# macOS
brew install tesseract
```

### From Source (recommended for development)

```bash
# 1. Clone the repository
git clone <your-repo-url>
cd pdf-to-markdown

# 2. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate          # Linux / macOS
# .venv\Scripts\activate           # Windows

# 3. Install the package + all dependencies in one step
pip install -e .
# This reads pyproject.toml and installs everything automatically.
```

---

## Usage

After installation, the `pdf2md` command is available on your PATH.

### Convert a PDF

```bash
# Basic conversion (output auto-derived: report.md)
pdf2md convert report.pdf

# Specify output path
pdf2md convert report.pdf output/report.md

# Convert specific pages only
pdf2md convert report.pdf --page-range "1-5,8,10-12"

# Disable OCR fallback (faster, native PDFs only)
pdf2md convert report.pdf --no-ocr-fallback

# Add page-break markers between pages
pdf2md convert report.pdf --page-breaks

# Verbose logging for debugging
pdf2md convert report.pdf --verbose
```

### Inspect PDF Metadata

```bash
pdf2md info report.pdf
```

Output example:
```
╭─ PDF Info — report.pdf ─────────────────────╮
│ File:              report.pdf                │
│ Pages:             42                        │
│ Image-only pages:  3                         │
│ Title:             Annual Report 2024        │
│ Author:            Jane Doe                  │
│ OCR available:     Yes                       │
╰──────────────────────────────────────────────╯
```

### Print Version

```bash
pdf2md version
```

### Help

```bash
pdf2md --help
pdf2md convert --help
```

---

## Docker

A pre-configured Dockerfile includes Tesseract OCR for zero-setup usage.

```bash
# Build the image
docker build -t pdf2md .

# Convert a PDF (mount current directory as /data)
docker run --rm -v $(pwd):/data pdf2md convert /data/input.pdf /data/output.md

# Inspect a PDF
docker run --rm -v $(pwd):/data pdf2md info /data/input.pdf

# With page range and verbose
docker run --rm -v $(pwd):/data pdf2md convert /data/input.pdf \
    --page-range "1-10" --verbose
```

---

## Running Tests

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run all tests with coverage
pytest tests/ -v --tb=short

# Run with coverage report
pytest tests/ --cov=src/pdf2md --cov-report=term-missing
```

---

## Known Limitations

| Limitation | Details |
|---|---|
| **Complex multi-column layouts** | PyMuPDF reads text in reading order by bounding box, which may interleave columns. Future work: use `page.get_text("words")` with spatial clustering. |
| **Tables in image PDFs** | pdfplumber cannot detect tables in scanned PDFs. OCR produces only raw text; table structure is lost. |
| **Right-to-left languages** | Tesseract requires a separate language pack (e.g., `tesseract-ocr-ara`). Pass the `lang` param to `pytesseract.image_to_string()` for RTL support. |
| **Encrypted PDFs** | Password-protected PDFs are rejected with a clear error. Future work: accept a `--password` CLI option. |
| **Embedded LaTeX / equations** | Mathematical formulae are extracted as raw Unicode text; no MathML or LaTeX rendering is attempted. |
| **Nested list indentation** | List nesting depth is not reliably detectable from PyMuPDF's bounding boxes without additional x-coordinate analysis. |
| **Large PDFs (100+ pages)** | The tool processes sequentially page-by-page; for very large documents consider the `--page-range` option to batch. |

---

## Project Structure

```
pdf-to-markdown/
├── src/
│   └── pdf2md/
│       ├── __init__.py          # Package; exposes public API
│       ├── main.py              # CLI entrypoint (typer)
│       ├── extractor.py         # Core PDF text/structure extraction
│       ├── ocr.py               # OCR fallback pipeline
│       ├── formatter.py         # Markdown assembly & post-processing
│       ├── table_extractor.py   # Table detection & pipe-table generation
│       └── utils.py             # Logging, file I/O, page-range parser
├── tests/
│   ├── __init__.py
│   ├── test_utils.py
│   ├── test_formatter.py
│   ├── test_ocr.py
│   └── test_table_extractor.py
├── samples/                     # Sample PDFs and their Markdown outputs
│   └── sugarclass_screening.md  # Example output included in the repo
├── sugarclass_screening_task.pdf # Included sample PDF for testing
├── pyproject.toml               # Modern Python packaging (PEP 517/518)
├── requirements.txt             # pip-compatible dependency list
├── Dockerfile                   # Multi-stage Docker image
├── .dockerignore
└── README.md
```

---

## License

MIT © 2026 Romjan
