"""Fast PDF text extraction with PyMuPDF: one unit per text block.

This is the “native text layer” channel. It keeps every source block's own
bounding box, so a two-column page highlights the actual paragraphs rather
than one rectangle spanning the gutter.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import fitz

from . import annotations
from .parsers.chunking import Unit, build_chunks, chunk_max_chars, clean_text, normalize_bbox, split_long_text
from .parsers.chunking import PageResult
from .parsers.lineboxes import bbox_key, line_groups, line_span_bbox


class PdfIngestError(ValueError):
    """Raised when a PDF cannot be turned into a searchable document."""


def open_pdf(pdf_bytes: bytes) -> fitz.Document:
    try:
        return fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:  # PyMuPDF raises several exception types here.
        raise PdfIngestError("无法读取这个 PDF，请确认文件没有损坏。") from exc


def check_readable(document: fitz.Document) -> None:
    if document.needs_pass:
        raise PdfIngestError("暂不支持加密或需要密码的 PDF。")
    if document.page_count == 0:
        raise PdfIngestError("PDF 中没有页面。")


def iter_pages(
    document: fitz.Document,
    *,
    doc_id: str,
    doc_name: str,
    start_page: int = 1,
) -> Iterator[PageResult]:
    """Yield one PageResult per page that carries text, in page order."""

    max_chars = chunk_max_chars(doc_name)
    for page_index in range(max(1, start_page) - 1, document.page_count):
        page_number = page_index + 1
        page = document.load_page(page_index)
        page_width = float(page.rect.width)
        page_height = float(page.rect.height)
        if page_width <= 0 or page_height <= 0:
            continue

        lines_by_block = line_groups(page)
        units: list[Unit] = []
        # text blocks are returned in content-stream order. Keeping that order is
        # usually better than sorting by y, which interleaves two-column pages.
        for block in page.get_text("blocks"):
            if len(block) < 7:
                continue

            x0, y0, x1, y1, raw_text, _block_no, block_type = block[:7]
            if int(block_type) != 0:
                continue

            text = clean_text(str(raw_text))
            if not text:
                continue

            bbox = normalize_bbox(float(x0), float(y0), float(x1), float(y1), page_width, page_height)
            if bbox is None:
                continue

            lines = lines_by_block.get(bbox_key((x0, y0, x1, y1)))
            cursor = 0
            for piece in split_long_text(text, max_chars):
                if not piece:
                    continue
                locator = bbox
                start = text.find(piece, cursor)
                if lines and piece != text and start >= 0:
                    sub_bbox = line_span_bbox(
                        lines, text, start, start + len(piece), page_width, page_height
                    )
                    if sub_bbox is not None:
                        locator = sub_bbox
                if start >= 0:
                    cursor = start + len(piece)
                units.append(Unit(text=piece, locator=locator))

        if units:
            yield PageResult(
                page=page_number,
                total_pages=document.page_count,
                chunks=build_chunks(
                    units,
                    doc_id=doc_id,
                    doc_name=doc_name,
                    page=page_number,
                    locate=_locator(page_number),
                    max_chars=max_chars,
                ),
            )


def _locator(page_number: int):
    """One bbox per source block (not one merged rectangle), plus their selectors."""

    def locate(group: list[Unit]) -> dict[str, Any]:
        bboxes: list[list[float]] = []
        seen: set[tuple[float, ...]] = set()
        for unit in group:
            key = tuple(unit.locator)
            if key not in seen:
                seen.add(key)
                bboxes.append(unit.locator)
        return {"bboxes": bboxes, "selectors": annotations.pdf_selectors(page_number, bboxes)}

    return locate


def extract_chunks(pdf_bytes: bytes, doc_id: str, doc_name: str) -> tuple[list[dict[str, Any]], int]:
    """Extract normalized, page-local chunks from a PDF byte string."""

    document = open_pdf(pdf_bytes)
    try:
        check_readable(document)
        chunks = [chunk for page in iter_pages(document, doc_id=doc_id, doc_name=doc_name) for chunk in page.chunks]
        if not chunks:
            raise PdfIngestError(
                "没有提取到可检索的文字。若这是扫描版 PDF，请先进行 OCR 后再上传。"
            )
        return chunks, document.page_count
    finally:
        document.close()
