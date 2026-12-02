"""PDF through its native text layer (PyMuPDF). Milliseconds per page.

Reading order follows the file's content stream, and tables, code and formulas
come through as plain text blocks. It is the default when the layout-model
channel (Docling) is not installed, and the fallback a user can force with
``PDF_PARSER=pymupdf``.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from ..ingest import PdfIngestError, check_readable, open_pdf
from ..ingest import iter_pages as iter_pdf_pages
from .base import ParseError
from .chunking import PageResult

name = "pymupdf"


def page_count(source: Path) -> int:
    document = None
    try:
        document = open_pdf(source.read_bytes())
        check_readable(document)
        return document.page_count
    except PdfIngestError as exc:
        raise ParseError(str(exc)) from exc
    finally:
        if document is not None:
            document.close()


def iter_pages(
    source: Path,
    *,
    doc_id: str,
    doc_name: str,
    start_page: int = 1,
    on_progress=None,
) -> Iterator[PageResult]:
    document = None
    try:
        document = open_pdf(source.read_bytes())
        check_readable(document)
        for page in iter_pdf_pages(document, doc_id=doc_id, doc_name=doc_name, start_page=start_page):
            if on_progress is not None and page.total_pages:
                on_progress(page.page / page.total_pages)
            yield page
    except PdfIngestError as exc:
        raise ParseError(str(exc)) from exc
    finally:
        if document is not None:
            document.close()
