"""Line-level geometry shared by the PDF parsers.

A layout parser (Docling) or a text-block parser (PyMuPDF) often produces one
rectangle for a whole paragraph. When that paragraph is split into several
chunks, reusing the paragraph rectangle makes every citation highlight the
whole block. These helpers map a piece of text back to the lines it actually
occupies, without changing chunk text or chunk boundaries.
"""

from __future__ import annotations

from typing import Any

from .chunking import clean_text, normalize_bbox


def bbox_key(bbox: Any) -> tuple[float, ...]:
    return tuple(round(float(value), 4) for value in bbox[:4])


def line_groups(page: Any) -> dict[tuple[float, ...], list[tuple[str, tuple[float, ...]]]]:
    """Line text and bbox for each text block, keyed by the block's bbox."""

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
            groups[bbox_key(bbox)] = lines
    return groups


def page_lines(page: Any) -> list[tuple[str, tuple[float, ...]]]:
    """All text lines on a page, in content-stream order."""

    lines: list[tuple[str, tuple[float, ...]]] = []
    for block in page.get_text("dict").get("blocks", []):
        if int(block.get("type", -1)) != 0:
            continue
        for line in block.get("lines", []):
            text = clean_text("".join(str(span.get("text") or "") for span in line.get("spans", [])))
            line_bbox = line.get("bbox") or ()
            if text and len(line_bbox) >= 4:
                lines.append((text, tuple(float(value) for value in line_bbox[:4])))
    return lines


def _union_bbox(
    boxes: list[tuple[float, ...]],
    page_width: float,
    page_height: float,
) -> list[float] | None:
    if not boxes:
        return None
    x0 = min(box[0] for box in boxes)
    y0 = min(box[1] for box in boxes)
    x1 = max(box[2] for box in boxes)
    y1 = max(box[3] for box in boxes)
    return normalize_bbox(x0, y0, x1, y1, page_width, page_height)


def line_span_bbox(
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
    return _union_bbox(selected, page_width, page_height)


def _normalized(value: str) -> str:
    return "".join(value.split())


def text_bbox(
    lines: list[tuple[str, tuple[float, ...]]],
    text: str,
    *,
    cursor: int = 0,
    page_width: float,
    page_height: float,
) -> tuple[list[float] | None, int]:
    """Find ``text`` in a page's lines with whitespace ignored.

    Returns ``(bbox, next_cursor)``; the cursor is a position in the
    whitespace-free page text so consecutive pieces of one item stay in order.
    ``(None, cursor)`` means the text could not be aligned; callers should fall
    back to the item's own rectangle.
    """

    target = _normalized(text)
    if not target:
        return None, cursor

    joined = ""
    ranges: list[tuple[int, int, tuple[float, ...]]] = []
    for line_text, line_bbox in lines:
        piece = _normalized(line_text)
        start = len(joined)
        joined += piece
        ranges.append((start, len(joined), line_bbox))

    position = joined.find(target, cursor)
    if position < 0:
        return None, cursor
    end = position + len(target)
    selected = [bbox for start, stop, bbox in ranges if stop > position and start < end]
    return _union_bbox(selected, page_width, page_height), end
