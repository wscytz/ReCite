"""Parser adapters and the routing between them.

An adapter turns a stored file into pages of chunks:

    adapter.page_count(source)
    adapter.iter_pages(source, doc_id=..., doc_name=..., start_page=1)
        -> Iterator[PageResult(page, total_pages, chunks)]

``start_page`` lets a retried job resume after its last committed page.
"""

from __future__ import annotations

import os
from typing import Any

from . import chunking, docling_pdf, epub, markdown_doc, pymupdf_pdf
from .base import ParseError
from .chunking import PageResult, Unit, add_text_quotes, build_chunks, merge_units

__all__ = ["ParseError", "PageResult", "Unit", "add_text_quotes", "build_chunks", "merge_units", "pdf_parser_name", "pick"]


def pick(document_format: str) -> Any:
    """The adapter for a stored document."""

    if document_format == "epub":
        return epub
    if document_format == "md":
        return markdown_doc
    if document_format == "pdf":
        return docling_pdf if pdf_parser_name() == "docling" else pymupdf_pdf
    raise ParseError(f"不支持的文件格式：{document_format}")


def pdf_parser_name() -> str:
    """Which PDF channel to use: ``auto`` (Docling when installed), ``docling``, ``pymupdf``."""

    setting = os.environ.get("PDF_PARSER", "auto").strip().lower() or "auto"
    if setting == "docling" and not docling_pdf.available():
        raise ParseError("PDF_PARSER=docling，但 Docling 未安装。请执行 uv sync --group worker，或改用 PDF_PARSER=pymupdf。")
    if setting in {"docling", "pymupdf"}:
        return setting
    if setting != "auto":
        raise ParseError(f"未知的 PDF_PARSER 取值：{setting}")
    return "docling" if docling_pdf.available() else "pymupdf"


def describe(document_format: str) -> Any:
    """Optional format metadata (EPUB / Markdown: section count and table of contents)."""

    if document_format == "epub":
        return getattr(epub, "describe", None)
    if document_format == "md":
        return getattr(markdown_doc, "describe", None)
    return None
