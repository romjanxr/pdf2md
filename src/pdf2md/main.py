"""
main.py — CLI entrypoint for pdf2md using Typer.

Commands:
    pdf2md convert <INPUT> [OUTPUT] [OPTIONS]
    pdf2md info    <INPUT>
    pdf2md version
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.text import Text

import fitz  # PyMuPDF — used for OCR page rendering

from pdf2md import __version__
from pdf2md.extractor import PDFExtractor, PageContent
from pdf2md.formatter import MarkdownFormatter
from pdf2md.ocr import OCRPageResult, is_ocr_available, ocr_page, parse_ocr_text
from pdf2md.table_extractor import ExtractedTable, TableExtractor
from pdf2md.utils import (
    parse_page_range,
    resolve_output_path,
    setup_logging,
    validate_input_path,
    write_markdown,
)

app = typer.Typer(
    name="pdf2md",
    help="[bold cyan]pdf2md[/bold cyan] — CPU-based PDF to Markdown converter with OCR fallback.",
    rich_markup_mode="rich",
    add_completion=False,
)

console = Console(stderr=True)


# ---------------------------------------------------------------------------
# `convert` command
# ---------------------------------------------------------------------------

@app.command()
def convert(
    input_pdf: Path = typer.Argument(
        ...,
        help="Path to the source PDF file.",
        show_default=False,
    ),
    output_md: Optional[Path] = typer.Argument(
        None,
        help="Path for the output Markdown file (auto-derived if omitted).",
        show_default=False,
    ),
    ocr_fallback: bool = typer.Option(
        True,
        "--ocr-fallback/--no-ocr-fallback",
        help="Enable OCR for image-only/scanned pages (requires tesseract).",
    ),
    page_range: Optional[str] = typer.Option(
        None,
        "--page-range",
        "-p",
        help='Pages to convert, e.g. "1-5,8,10-12". Default: all pages.',
        metavar="RANGE",
    ),
    page_breaks: bool = typer.Option(
        False,
        "--page-breaks/--no-page-breaks",
        help="Insert page-break markers between pages in the output.",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable verbose/debug logging.",
    ),
) -> None:
    """Convert a PDF file to Markdown.

    Examples:

    \b
        pdf2md convert report.pdf
        pdf2md convert report.pdf output.md --page-range "1-10"
        pdf2md convert scanned.pdf --ocr-fallback --verbose
    """
    logger = setup_logging(verbose)
    start_time = time.perf_counter()

    # --- Validate input ---
    try:
        validate_input_path(input_pdf)
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    output_path = resolve_output_path(input_pdf, output_md)

    console.print(
        Panel(
            Text.from_markup(
                f"[bold]Input:[/bold]  {input_pdf}\n"
                f"[bold]Output:[/bold] {output_path}\n"
                f"[bold]OCR:[/bold]    {'enabled' if ocr_fallback else 'disabled'}"
            ),
            title="[bold cyan]pdf2md convert[/bold cyan]",
            expand=False,
        )
    )


    # --- Extract ---
    pages: list[PageContent] = []
    tables: list[ExtractedTable] = []
    ocr_blocks_by_page: dict[int, list] = {}
    page_indices: Optional[list[int]] = None

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        TimeElapsedColumn(),
        console=console,
        transient=True,
    ) as progress:

        # Step 1: open document and resolve page range
        try:
            extractor = PDFExtractor(input_pdf)
            with extractor as ext:
                total_pages = ext.page_count

                if page_range:
                    try:
                        page_indices = parse_page_range(page_range, total_pages)
                    except ValueError as exc:
                        console.print(f"[bold red]Error:[/bold red] {exc}")
                        raise typer.Exit(code=1)
                else:
                    page_indices = list(range(total_pages))

                task = progress.add_task(
                    f"Extracting text ({len(page_indices)} pages)…",
                    total=len(page_indices),
                )

                for pg in ext.extract_pages(page_indices):
                    pages.append(pg)
                    progress.advance(task)

        except (RuntimeError, ValueError) as exc:
            console.print(f"[bold red]Extraction failed:[/bold red] {exc}")
            logger.exception("Extraction error")
            raise typer.Exit(code=2)

        # Step 2: table extraction
        tbl_task = progress.add_task("Detecting tables…", total=None)
        try:
            with TableExtractor(input_pdf) as te:
                tables = list(te.extract_tables(page_indices))
            logger.info("Tables found: %d", len(tables))
        except Exception as exc:
            logger.warning("Table extraction failed: %s", exc)
        finally:
            progress.update(tbl_task, completed=True, total=1, visible=False)

        # Step 3: OCR for image-only pages
        image_only_pages = [pg for pg in pages if pg.is_image_only]
        if ocr_fallback and image_only_pages:
            # Only warn about missing Tesseract if the PDF actually needs OCR
            if not is_ocr_available():
                console.print(
                    "[yellow]Warning:[/yellow] This PDF has "
                    f"{len(image_only_pages)} image-only page(s) that require OCR, "
                    "but Tesseract is not installed.\n"
                    "Install with: [bold]sudo apt-get install tesseract-ocr[/bold]"
                )
            else:
                ocr_task = progress.add_task(
                    f"OCR ({len(image_only_pages)} image page(s))…",
                    total=len(image_only_pages),
                )
                try:
                    doc = fitz.open(str(input_pdf))
                    for pg in image_only_pages:
                        result: OCRPageResult = ocr_page(doc, pg.page_number - 1)
                        if result.success and result.raw_text:
                            ocr_blocks_by_page[pg.page_number] = parse_ocr_text(result.raw_text)
                        progress.advance(ocr_task)
                    doc.close()
                except Exception as exc:
                    logger.warning("OCR step error: %s", exc)

    # --- Format ---
    formatter = MarkdownFormatter(include_page_breaks=page_breaks)
    try:
        markdown_content = formatter.format(
            pages,
            tables=tables,
            ocr_blocks_by_page=ocr_blocks_by_page,
        )
    except Exception as exc:
        console.print(f"[bold red]Formatting failed:[/bold red] {exc}")
        logger.exception("Formatting error")
        raise typer.Exit(code=3)

    # --- Write output ---
    try:
        write_markdown(markdown_content, output_path)
    except IOError as exc:
        console.print(f"[bold red]Write failed:[/bold red] {exc}")
        raise typer.Exit(code=4)

    elapsed = time.perf_counter() - start_time
    char_count = len(markdown_content)
    console.print(
        f"[bold green]✓ Done[/bold green] — "
        f"{len(pages)} page(s) processed, "
        f"{len(tables)} table(s), "
        f"{len(image_only_pages)} OCR page(s). "
        f"Output: [bold]{output_path}[/bold] "
        f"({char_count:,} chars, {elapsed:.2f}s)"
    )


# ---------------------------------------------------------------------------
# `info` command
# ---------------------------------------------------------------------------

@app.command()
def info(
    input_pdf: Path = typer.Argument(..., help="PDF to inspect."),
) -> None:
    """Display metadata and page statistics for a PDF file."""
    try:
        validate_input_path(input_pdf)
    except (FileNotFoundError, ValueError) as exc:
        console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=1)

    try:
        doc = fitz.open(str(input_pdf))
    except Exception as exc:
        console.print(f"[bold red]Cannot open PDF:[/bold red] {exc}")
        raise typer.Exit(code=2)

    meta = doc.metadata or {}
    total_pages = len(doc)
    image_pages = sum(
        1 for p in doc if len(p.get_text("text").strip()) < 30
    )
    doc.close()

    from rich.markup import escape as _esc

    def _safe(val: str) -> str:
        return _esc(str(val)) if val else "—"

    rows = [
        ("File", _safe(str(input_pdf))),
        ("Pages", str(total_pages)),
        ("Image-only pages", str(image_pages)),
        ("Title", _safe(meta.get("title", ""))),
        ("Author", _safe(meta.get("author", ""))),
        ("Producer", _safe(meta.get("producer", ""))),
        ("CreationDate", _safe(meta.get("creationDate", ""))),
        ("OCR available", "Yes" if is_ocr_available() else "No (tesseract missing)"),
    ]

    console.print(Panel(
        "\n".join(f"[bold]{k}:[/bold] {v}" for k, v in rows),
        title=f"[bold cyan]PDF Info — {_esc(input_pdf.name)}[/bold cyan]",
        expand=False,
    ))


# ---------------------------------------------------------------------------
# `version` command
# ---------------------------------------------------------------------------

@app.command()
def version() -> None:
    """Print the pdf2md version and exit."""
    console.print(f"[bold cyan]pdf2md[/bold cyan] v{__version__}")


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app()
