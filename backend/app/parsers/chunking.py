"""Text chunking shared by every parser adapter.

A parser turns a page (or an EPUB chapter) into *units* — one per text block,
carrying whatever locator that format uses. This module merges neighbouring
units into chunks of at most ``MAX_CHUNK_CHARS`` without ever crossing a page,
and gives each chunk its W3C selectors.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

from .. import annotations

MAX_CHUNK_CHARS = 450
OCR_CHUNK_MAX_CHARS = 120
MAX_HEADING_CHARS = 300

_SPACES_RE = re.compile(r"[ \t]+")
_SENTENCE_BREAK_RE = re.compile(r"(?<=[。！？!?；;\n])")


def chunk_max_chars(doc_name: str) -> int:
    """OCR pages get finer chunks so a citation highlights a few lines, not a page.

    The OCR tool writes ``*.ocr.pdf``. The text layer of those files is one
    line per block, so the normal 450-character merge turns most of a page into
    one citation rectangle. Keeping the same block text but merging fewer lines
    makes highlights precise without changing OCR or the chunk fields.
    """

    name = doc_name.strip().lower()
    if not (name.endswith(".ocr.pdf") or ".ocr." in name):
        return MAX_CHUNK_CHARS
    try:
        return max(40, int(os.getenv("OCR_CHUNK_MAX_CHARS", str(OCR_CHUNK_MAX_CHARS))))
    except ValueError:
        return OCR_CHUNK_MAX_CHARS


@dataclass(slots=True)
class Unit:
    """One text block. ``locator`` is whatever the adapter needs to point at it."""

    text: str
    locator: Any = None
    # Code and preformatted text keep their inner whitespace.
    verbatim: bool = False
    # Heading units open a new section; every chunk until the next heading
    # inherits it as context.
    heading: bool = False


@dataclass(slots=True)
class PageResult:
    """One page's worth of chunks (an EPUB “page” is one spine chapter)."""

    page: int
    total_pages: int
    chunks: list[dict[str, Any]] = field(default_factory=list)


def clean_text(text: str, *, verbatim: bool = False) -> str:
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    if verbatim:
        return "\n".join(line.rstrip() for line in text.split("\n")).strip("\n")

    lines: list[str] = []
    for line in text.split("\n"):
        line = _SPACES_RE.sub(" ", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def normalize_bbox(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    page_width: float,
    page_height: float,
) -> list[float] | None:
    """Top-left origin, 0..1 on both axes, 4 decimals. None when degenerate."""

    left = _clamp(x0 / page_width)
    top = _clamp(y0 / page_height)
    right = _clamp(x1 / page_width)
    bottom = _clamp(y1 / page_height)

    if right <= left or bottom <= top:
        return None

    return [round(left, 4), round(top, 4), round(right, 4), round(bottom, 4)]


def _clamp(value: float) -> float:
    return min(1.0, max(0.0, value))


def split_long_text(text: str, max_chars: int, *, verbatim: bool = False) -> list[str]:
    """Split only oversized blocks, preferring sentence boundaries."""

    if len(text) <= max_chars:
        return [text.strip()] if text.strip() else []

    pieces: list[str] = []
    buffer = ""
    if verbatim:
        for line in text.split("\n"):
            while len(line) > max_chars:
                if buffer:
                    pieces.append(buffer.strip())
                    buffer = ""
                pieces.append(line[:max_chars].strip())
                line = line[max_chars:]
            if buffer and len(buffer) + 1 + len(line) > max_chars:
                pieces.append(buffer.strip())
                buffer = line
            else:
                buffer = f"{buffer}\n{line}" if buffer else line
        if buffer.strip():
            pieces.append(buffer.strip())
        return [piece for piece in pieces if piece]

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


def merge_units(units: list[Unit], max_chars: int = MAX_CHUNK_CHARS) -> list[list[Unit]]:
    """Greedy merge of consecutive units that fit in one chunk."""

    groups: list[list[Unit]] = []
    group: list[Unit] = []
    length = 0

    def flush() -> None:
        nonlocal group, length
        if group and "".join(unit.text for unit in group).strip():
            groups.append(group)
        group = []
        length = 0

    for unit in units:
        if group and unit.heading and not all(item.heading for item in group):
            flush()
        separator_length = 1 if group else 0
        if group and length + separator_length + len(unit.text) > max_chars:
            flush()

        length += separator_length + len(unit.text)
        group.append(unit)

    flush()
    return groups


def build_chunks(
    units: list[Unit],
    *,
    doc_id: str,
    doc_name: str,
    page: int,
    locate=None,
    initial_heading: str | None = None,
    max_chars: int = MAX_CHUNK_CHARS,
) -> list[dict[str, Any]]:
    """Merge units into page-local chunks.

    ``locate(group)`` returns the format-specific locator fields for a chunk
    (``bboxes`` for PDF, ``cfi`` for EPUB). A chunk's ``heading`` is the nearest
    heading unit at or before it, carried in through ``initial_heading`` when
    the section started on an earlier page. ``max_chars`` lets OCR documents
    use a finer granularity than ordinary PDFs.
    """

    chunks: list[dict[str, Any]] = []
    heading = initial_heading
    groups = merge_units(units, max_chars=max_chars)

    for index, group in enumerate(groups):
        text = "\n".join(unit.text for unit in group).strip()
        if not text:
            continue
        for unit in group:
            if unit.heading:
                heading = unit.text.strip()[:MAX_HEADING_CHARS]

        chunk: dict[str, Any] = {
            "id": f"{doc_id}_p{page}_{len(chunks)}",
            "doc_id": doc_id,
            "doc_name": doc_name,
            "page": page,
            "text": text,
        }
        if locate is not None:
            chunk.update(locate(group))
        if heading:
            chunk["heading"] = heading
        chunks.append(chunk)

    add_text_quotes(chunks)
    return chunks


def add_text_quotes(chunks: list[dict[str, Any]]) -> None:
    """Append each chunk's TextQuoteSelector, anchored by its neighbours."""

    for index, chunk in enumerate(chunks):
        before = str(chunks[index - 1]["text"]) if index > 0 else ""
        after = str(chunks[index + 1]["text"]) if index + 1 < len(chunks) else ""
        chunk["selectors"] = [
            *chunk.get("selectors", []),
            annotations.text_quote_selector(str(chunk["text"]), before=before, after=after),
        ]
