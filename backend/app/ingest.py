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
from .parsers.chunking import MAX_CHUNK_CHARS, Unit, build_chunks, clean_text, normalize_bbox, split_long_text
from .parsers.chunking import PageResult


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


def _bbox_key(bbox: Any) -> tuple[float, ...]:
    return tuple(round(float(value), 4) for value in bbox[:4])


def _line_groups(page: fitz.Page) -> dict[tuple[float, ...], list[tuple[str, tuple[float, ...]]]]:
    """Line text and bbox for each text block, keyed by the block's bbox.

    ``get_text("blocks")`` gives one paragraph rectangle; ``get_text("dict")``
    exposes the lines inside it. The keys match exactly, so a block split into
    several chunks can point each chunk at the lines it actually contains.
    """

    groups: dict[tuple[float, ...], list[tuple[str, tuple[float, ...]]]] = {}
    for block in page.get_text("dict").get("blocks", []):
        if int(block.get("type", -1)) != 0:
            continue
        bbox = block.get("bbox") or ()
        if len(bbox) < 4:
            continue
        lines: list[tuple[str, tuple[float, ...]]] = []
        for line in block.get("lines", []):
            text = clean_text("".join(str(span.get("text") or "") for span in line.get("spans", [])))
            line_bbox = line.get("bbox") or ()
            if text and len(line_bbox) >= 4:
                lines.append((text, tuple(float(value) for value in line_bbox[:4])))
        if lines:
            groups[_bbox_key(bbox)] = lines
    return groups


def _line_span_bbox(
    lines: list[tuple[str, tuple[float, ...]]],
    text: str,
    start: int,
    end: int,
    page_width: float,
    page_height: float,
) -> list[float] | None:
    """Union of the line boxes overlapping ``text[start:end]``."""

    joined = "\n".join(line_text for line_text, _ in lines)
    if joined != text:
        return None

    selected: list[tuple[float, ...]] = []
    offset = 0
    for line_text, line_bbox in lines:
        line_end = offset + len(line_text)
        if line_end > start and offset < end:
            selected.append(line_bbox)
        offset = line_end + 1
    if not selected:
        return None

    x0 = min(bbox[0] for bbox in selected)
    y0 = min(bbox[1] for bbox in selected)
    x1 = max(bbox[2] for bbox in selected)
    y1 = max(bbox[3] for bbox in selected)
    return normalize_bbox(x0, y0, x1, y1, page_width, page_height)


def iter_pages(
    document: fitz.Document,
    *,
    doc_id: str,
    doc_name: str,
    start_page: int = 1,
) -> Iterator[PageResult]:
    """Yield one PageResult per page that carries text, in page order."""

    for page_index in range(max(1, start_page) - 1, document.page_count):
        page_number = page_index + 1
        page = document.load_page(page_index)
        page_width = float(page.rect.width)
        page_height = float(page.rect.height)
        if page_width <= 0 or page_height <= 0:
            continue

        lines_by_block = _line_groups(page)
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

            lines = lines_by_block.get(_bbox_key((x0, y0, x1, y1)))
            cursor = 0
            for piece in split_long_text(text, MAX_CHUNK_CHARS):
                if not piece:
                    continue
                locator = bbox
                start = text.find(piece, cursor)
                if lines and piece != text and start >= 0:
                    sub_bbox = _line_span_bbox(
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
                chunks=build_chunks(units, doc_id=doc_id, doc_name=doc_name, page=page_number, locate=_locator(page_number)),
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
