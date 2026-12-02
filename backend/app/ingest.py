"""PDF text extraction and page-local chunk construction."""

from __future__ import annotations

import re
from typing import Any

import fitz

MAX_CHUNK_CHARS = 450

_SPACES_RE = re.compile(r"[ \t]+")
_SENTENCE_BREAK_RE = re.compile(r"(?<=[。！？!?；;\n])")


class PdfIngestError(ValueError):
    """Raised when a PDF cannot be turned into a searchable document."""


def extract_chunks(pdf_bytes: bytes, doc_id: str, doc_name: str) -> tuple[list[dict[str, Any]], int]:
    """Extract normalized, page-local chunks from a PDF byte string.

    Each chunk stores every source text block's bounding box separately. A
    two-column layout therefore highlights the actual paragraphs rather than
    one large rectangle spanning the gutter.
    """

    try:
        document = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:  # PyMuPDF raises several exception types here.
        raise PdfIngestError("无法读取这个 PDF，请确认文件没有损坏。") from exc

    try:
        if document.needs_pass:
            raise PdfIngestError("暂不支持加密或需要密码的 PDF。")
        if document.page_count == 0:
            raise PdfIngestError("PDF 中没有页面。")

        chunks: list[dict[str, Any]] = []

        for page_index in range(document.page_count):
            page_number = page_index + 1
            page = document.load_page(page_index)
            page_width = float(page.rect.width)
            page_height = float(page.rect.height)

            if page_width <= 0 or page_height <= 0:
                continue

            page_chunks = _chunks_for_page(
                page=page,
                page_number=page_number,
                page_width=page_width,
                page_height=page_height,
                doc_id=doc_id,
                doc_name=doc_name,
            )
            chunks.extend(page_chunks)

        if not chunks:
            raise PdfIngestError(
                "没有提取到可检索的文字。若这是扫描版 PDF，请先进行 OCR 后再上传。"
            )

        return chunks, document.page_count
    finally:
        document.close()


def _chunks_for_page(
    *,
    page: fitz.Page,
    page_number: int,
    page_width: float,
    page_height: float,
    doc_id: str,
    doc_name: str,
) -> list[dict[str, Any]]:
    units: list[tuple[str, list[float]]] = []

    # text blocks are returned in content-stream order. Keeping that order is
    # usually better than sorting by y, which interleaves two-column pages.
    for block in page.get_text("blocks"):
        if len(block) < 7:
            continue

        x0, y0, x1, y1, raw_text, _block_no, block_type = block[:7]
        if int(block_type) != 0:
            continue

        text = _clean_text(str(raw_text))
        if not text:
            continue

        bbox = _normalize_bbox(
            float(x0),
            float(y0),
            float(x1),
            float(y1),
            page_width,
            page_height,
        )
        if bbox is None:
            continue

        for piece in _split_long_text(text, MAX_CHUNK_CHARS):
            if piece:
                units.append((piece, bbox))

    merged = _merge_units(units)
    chunks: list[dict[str, Any]] = []

    for index, (text, bboxes) in enumerate(merged):
        chunks.append(
            {
                "id": f"{doc_id}_p{page_number}_{index}",
                "doc_id": doc_id,
                "doc_name": doc_name,
                "page": page_number,
                "text": text,
                "bboxes": bboxes,
            }
        )

    return chunks


def _clean_text(text: str) -> str:
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for line in text.split("\n"):
        line = _SPACES_RE.sub(" ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _normalize_bbox(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    page_width: float,
    page_height: float,
) -> list[float] | None:
    left = _clamp(x0 / page_width)
    top = _clamp(y0 / page_height)
    right = _clamp(x1 / page_width)
    bottom = _clamp(y1 / page_height)

    if right <= left or bottom <= top:
        return None

    return [round(left, 4), round(top, 4), round(right, 4), round(bottom, 4)]


def _clamp(value: float) -> float:
    return min(1.0, max(0.0, value))


def _split_long_text(text: str, max_chars: int) -> list[str]:
    """Split only oversized blocks, preferring sentence boundaries."""

    if len(text) <= max_chars:
        return [text.strip()] if text.strip() else []

    pieces: list[str] = []
    buffer = ""

    for sentence in _SENTENCE_BREAK_RE.split(text):
        if not sentence:
            continue

        while len(sentence) > max_chars:
            if buffer:
                pieces.append(buffer.strip())
                buffer = ""
            pieces.append(sentence[:max_chars].strip())
            sentence = sentence[max_chars:]

        if buffer and len(buffer) + len(sentence) > max_chars:
            pieces.append(buffer.strip())
            buffer = sentence
        else:
            buffer += sentence

    if buffer.strip():
        pieces.append(buffer.strip())

    return [piece for piece in pieces if piece]


def _merge_units(units: list[tuple[str, list[float]]]) -> list[tuple[str, list[list[float]]]]:
    merged: list[tuple[str, list[list[float]]]] = []
    buffer_parts: list[str] = []
    buffer_boxes: list[list[float]] = []
    buffer_length = 0

    def flush() -> None:
        nonlocal buffer_parts, buffer_boxes, buffer_length

        if not buffer_parts:
            return

        text = "\n".join(buffer_parts).strip()
        if text:
            unique_boxes: list[list[float]] = []
            seen: set[tuple[float, ...]] = set()
            for bbox in buffer_boxes:
                key = tuple(bbox)
                if key not in seen:
                    seen.add(key)
                    unique_boxes.append(bbox)
            merged.append((text, unique_boxes))

        buffer_parts = []
        buffer_boxes = []
        buffer_length = 0

    for text, bbox in units:
        separator_length = 1 if buffer_parts else 0
        if buffer_parts and buffer_length + separator_length + len(text) > MAX_CHUNK_CHARS:
            flush()

        if not buffer_parts:
            buffer_length = 0
        else:
            buffer_length += 1

        buffer_parts.append(text)
        buffer_boxes.append(bbox)
        buffer_length += len(text)

    flush()
    return merged
