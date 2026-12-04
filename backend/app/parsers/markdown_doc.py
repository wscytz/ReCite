"""Structure-aware Markdown parser: sections, intact code fences, and header-preserving tables.

A Markdown "page" is one heading-delimited section (1-based). That matches how
EPUB maps chapters to ``page`` and keeps deep links, citations, annotations,
and exports uniform across PDF, EPUB and Markdown.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import annotations
from .base import ParseError
from .chunking import PageResult, Unit, build_chunks, split_long_text

name = "markdown"

MAX_MD_CHUNK_CHARS = 550
MAX_TABLE_CHUNK_CHARS = 700
MAX_CODE_CHUNK_CHARS = 1_600

_ATX_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)(?:[ \t]+#+[ \t]*)?$")
_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_HR_RE = re.compile(r"^[ ]{0,3}(?:(?:-[ ]*){3,}|(?:\*[ ]*){3,}|(?:_[ ]*){3,})$")
_TABLE_DELIM_RE = re.compile(r"^[ ]{0,3}\|?[ \t]*:?-{3,}:?[ \t]*(?:\|[ \t]*:?-{3,}:?[ \t]*)+\|?[ \t]*$")
_LIST_ITEM_RE = re.compile(r"^[ ]{0,4}(?:[-+*]|\d+[.)])[ \t]+")
_FRONTMATTER_END_RE = re.compile(r"^(?:---|\.\.\.)[ \t]*$")
_INLINE_MD_RE = re.compile(r"[`*_~]+")


@dataclass(slots=True)
class MarkdownSection:
    section: int
    level: int
    title: str
    breadcrumb: str
    line_start: int
    line_end: int
    markdown: str


def _decode_markdown(source: Path) -> str:
    try:
        raw = source.read_bytes()
    except OSError as exc:
        raise ParseError(f"无法读取 Markdown 文件：{exc}") from exc
    if b"\x00" in raw:
        raise ParseError("Markdown 文件包含二进制空字节，无法解析。")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ParseError("Markdown 文件不是有效的 UTF-8 编码。") from exc
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _clean_heading_label(raw_title: str) -> str:
    cleaned = _INLINE_MD_RE.sub("", raw_title).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned or raw_title.strip()


def _strip_frontmatter(lines: list[str]) -> tuple[int, dict[str, str]]:
    """Return the 0-based start index after optional YAML frontmatter."""

    if len(lines) < 3 or lines[0].strip() != "---":
        return 0, {}
    meta: dict[str, str] = {}
    for idx in range(1, min(len(lines), 120)):
        line = lines[idx]
        if _FRONTMATTER_END_RE.match(line):
            return idx + 1, meta
        if ":" in line and not line.startswith((" ", "\t", "-")):
            key, _, val = line.partition(":")
            meta[key.strip()] = val.strip().strip("\"'")
    return 0, {}


def _is_fence_close(line: str, fence_char: str, fence_len: int) -> bool:
    stripped = line.lstrip(" ")
    if len(line) - len(stripped) > 3:
        return False
    if not stripped.startswith(fence_char * fence_len):
        return False
    return stripped.strip(fence_char).strip() == ""


def parse_sections(text: str, *, fallback_title: str = "正文") -> list[MarkdownSection]:
    """Split Markdown text into heading-delimited sections without breaking code fences."""

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    start_idx, frontmatter = _strip_frontmatter(lines)

    # Collect heading boundaries outside fenced code blocks.
    boundaries: list[tuple[int, int, str]] = []  # (0-based line index, level, raw title)
    fence_char = ""
    fence_len = 0
    for idx in range(start_idx, len(lines)):
        line = lines[idx]
        if fence_char:
            if _is_fence_close(line, fence_char, fence_len):
                fence_char = ""
                fence_len = 0
            continue
        fence_match = _FENCE_OPEN_RE.match(line)
        if fence_match:
            token = fence_match.group(1)
            fence_char = token[0]
            fence_len = len(token)
            continue
        heading_match = _ATX_HEADING_RE.match(line)
        if heading_match:
            boundaries.append((idx, len(heading_match.group(1)), heading_match.group(2).strip()))

    doc_title = frontmatter.get("title") or fallback_title
    raw_slices: list[tuple[int, int, int, str]] = []  # (start0, end0_excl, level, title)

    if not boundaries:
        if any(line.strip() for line in lines[start_idx:]):
            raw_slices.append((start_idx, len(lines), 0, doc_title))
    else:
        first_heading_idx = boundaries[0][0]
        if any(line.strip() for line in lines[start_idx:first_heading_idx]):
            raw_slices.append((start_idx, first_heading_idx, 0, doc_title))
        for pos, (line_idx, level, raw_title) in enumerate(boundaries):
            end_idx = boundaries[pos + 1][0] if pos + 1 < len(boundaries) else len(lines)
            raw_slices.append((line_idx, end_idx, level, raw_title))

    sections: list[MarkdownSection] = []
    heading_stack: list[tuple[int, str]] = []

    for start0, end0, level, raw_title in raw_slices:
        slice_lines = lines[start0:end0]
        # Trim trailing blank lines for cleaner section bounds.
        trimmed_end0 = end0
        while trimmed_end0 > start0 and not lines[trimmed_end0 - 1].strip():
            trimmed_end0 -= 1
        if trimmed_end0 <= start0:
            continue
        slice_lines = lines[start0:trimmed_end0]
        label = _clean_heading_label(raw_title)
        if level > 0:
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, label))
            breadcrumb = " > ".join(item[1] for item in heading_stack)
        else:
            breadcrumb = label

        sections.append(
            MarkdownSection(
                section=len(sections) + 1,
                level=level,
                title=label,
                breadcrumb=breadcrumb,
                line_start=start0 + 1,
                line_end=trimmed_end0,
                markdown="\n".join(slice_lines),
            )
        )

    return sections


def _table_chunks(
    header_line: str,
    delim_line: str,
    body_rows: list[tuple[int, str]],
    header_line_no: int,
) -> list[Unit]:
    """Group table rows into readable chunks, repeating the header in every slice."""

    prefix = f"{header_line}\n{delim_line}"
    if not body_rows:
        return [Unit(text=prefix, locator=(header_line_no, header_line_no + 1), verbatim=True)]

    units: list[Unit] = []
    current_rows: list[tuple[int, str]] = []
    current_len = len(prefix)

    def flush() -> None:
        nonlocal current_rows, current_len
        if not current_rows:
            return
        body = "\n".join(row_text for _, row_text in current_rows)
        first_line = header_line_no if not units else current_rows[0][0]
        last_line = current_rows[-1][0]
        units.append(Unit(text=f"{prefix}\n{body}", locator=(first_line, last_line), verbatim=True))
        current_rows = []
        current_len = len(prefix)

    for line_no, row_text in body_rows:
        added = 1 + len(row_text)
        if current_rows and current_len + added > MAX_TABLE_CHUNK_CHARS:
            flush()
        current_rows.append((line_no, row_text))
        current_len += added
    flush()
    return units


def _section_units(section: MarkdownSection) -> list[Unit]:
    """Turn one Markdown section into structure-preserving chunk units."""

    lines = section.markdown.split("\n")
    base_line = section.line_start
    units: list[Unit] = []
    idx = 0
    total = len(lines)

    while idx < total:
        line = lines[idx]
        stripped = line.strip()
        if not stripped or _HR_RE.match(line):
            idx += 1
            continue

        # 1. Heading line
        heading_match = _ATX_HEADING_RE.match(line)
        if heading_match:
            line_no = base_line + idx
            units.append(
                Unit(
                    text=_clean_heading_label(heading_match.group(2)),
                    locator=(line_no, line_no),
                    heading=True,
                )
            )
            idx += 1
            continue

        # 2. Fenced code block (kept intact unless very long)
        fence_match = _FENCE_OPEN_RE.match(line)
        if fence_match:
            token = fence_match.group(1)
            fence_char, fence_len = token[0], len(token)
            start_i = idx
            idx += 1
            while idx < total and not _is_fence_close(lines[idx], fence_char, fence_len):
                idx += 1
            if idx < total:
                idx += 1  # include closing fence
            block_text = "\n".join(lines[start_i:idx]).strip("\n")
            l_start = base_line + start_i
            l_end = base_line + idx - 1
            if len(block_text) <= MAX_CODE_CHUNK_CHARS:
                units.append(Unit(text=block_text, locator=(l_start, l_end), verbatim=True))
            else:
                for piece in split_long_text(block_text, MAX_CODE_CHUNK_CHARS, verbatim=True):
                    units.append(Unit(text=piece, locator=(l_start, l_end), verbatim=True))
            continue

        # 3. GFM pipe table (header + delimiter + body rows)
        if "|" in line and idx + 1 < total and _TABLE_DELIM_RE.match(lines[idx + 1]):
            header_line = line.strip()
            delim_line = lines[idx + 1].strip()
            header_line_no = base_line + idx
            idx += 2
            body_rows: list[tuple[int, str]] = []
            while idx < total:
                row = lines[idx]
                if not row.strip() or "|" not in row or _ATX_HEADING_RE.match(row) or _FENCE_OPEN_RE.match(row):
                    break
                body_rows.append((base_line + idx, row.strip()))
                idx += 1
            units.extend(_table_chunks(header_line, delim_line, body_rows, header_line_no))
            continue

        # 4. Blockquote run
        if stripped.startswith(">"):
            start_i = idx
            quote_lines: list[str] = []
            while idx < total and lines[idx].strip().startswith(">"):
                quote_lines.append(lines[idx].strip())
                idx += 1
            text = "\n".join(quote_lines)
            l_start = base_line + start_i
            l_end = base_line + idx - 1
            for piece in split_long_text(text, MAX_MD_CHUNK_CHARS):
                units.append(Unit(text=piece, locator=(l_start, l_end)))
            continue

        # 5. List item (plus any indented continuation lines)
        if _LIST_ITEM_RE.match(line):
            start_i = idx
            item_lines = [line.rstrip()]
            idx += 1
            while idx < total:
                nxt = lines[idx]
                if not nxt.strip():
                    break
                if (
                    _ATX_HEADING_RE.match(nxt)
                    or _FENCE_OPEN_RE.match(nxt)
                    or _LIST_ITEM_RE.match(nxt)
                    or _HR_RE.match(nxt)
                    or nxt.strip().startswith(">")
                ):
                    break
                if nxt.startswith((" ", "\t")):
                    item_lines.append(nxt.rstrip())
                    idx += 1
                else:
                    break
            text = "\n".join(item_lines).strip()
            l_start = base_line + start_i
            l_end = base_line + idx - 1
            for piece in split_long_text(text, MAX_MD_CHUNK_CHARS):
                units.append(Unit(text=piece, locator=(l_start, l_end)))
            continue

        # 6. Regular paragraph
        start_i = idx
        para_lines: list[str] = []
        while idx < total:
            cur = lines[idx]
            if not cur.strip():
                break
            if idx > start_i and (
                _ATX_HEADING_RE.match(cur)
                or _FENCE_OPEN_RE.match(cur)
                or _HR_RE.match(cur)
                or cur.strip().startswith(">")
                or _LIST_ITEM_RE.match(cur)
                or ("|" in cur and idx + 1 < total and _TABLE_DELIM_RE.match(lines[idx + 1]))
            ):
                break
            para_lines.append(cur.strip())
            idx += 1
        text = "\n".join(para_lines).strip()
        l_start = base_line + start_i
        l_end = base_line + idx - 1
        for piece in split_long_text(text, MAX_MD_CHUNK_CHARS):
            units.append(Unit(text=piece, locator=(l_start, l_end)))

    return units


def _locate_group(section_no: int):
    def _locate(group: list[Unit]) -> dict[str, Any]:
        starts = [unit.locator[0] for unit in group if isinstance(unit.locator, tuple)]
        ends = [unit.locator[1] for unit in group if isinstance(unit.locator, tuple)]
        line_start = min(starts) if starts else None
        line_end = max(ends) if ends else None
        return {
            "bboxes": [],
            "selectors": annotations.markdown_selectors(section_no, line_start, line_end),
        }

    return _locate


def page_count(source: Path) -> int:
    text = _decode_markdown(source)
    return len(parse_sections(text, fallback_title=source.stem))


def describe(source: Path) -> dict[str, Any]:
    text = _decode_markdown(source)
    sections = parse_sections(text, fallback_title=source.stem)
    toc = [
        {
            "label": sec.title,
            "href": f"section-{sec.section}",
            "level": str(max(1, sec.level)),
        }
        for sec in sections
        if sec.level > 0
    ]
    return {"pages": len(sections), "toc": toc}


def document_sections(source: Path, *, fallback_title: str = "正文") -> tuple[str, list[dict[str, Any]]]:
    """Raw Markdown text plus parsed sections for the interactive Markdown viewer."""

    raw = _decode_markdown(source)
    sections = parse_sections(raw, fallback_title=fallback_title)
    return raw, [
        {
            "section": sec.section,
            "level": sec.level,
            "title": sec.title,
            "breadcrumb": sec.breadcrumb,
            "line_start": sec.line_start,
            "line_end": sec.line_end,
            "markdown": sec.markdown,
        }
        for sec in sections
    ]


def iter_pages(
    source: Path,
    *,
    doc_id: str,
    doc_name: str,
    start_page: int = 1,
    on_progress=None,
) -> Iterator[PageResult]:
    raw = _decode_markdown(source)
    sections = parse_sections(raw, fallback_title=Path(doc_name).stem or "正文")
    total = len(sections)
    if total == 0:
        return

    for sec in sections:
        if sec.section < start_page:
            continue
        units = _section_units(sec)
        chunks = build_chunks(
            units,
            doc_id=doc_id,
            doc_name=doc_name,
            page=sec.section,
            locate=_locate_group(sec.section),
            initial_heading=sec.breadcrumb,
            max_chars=MAX_MD_CHUNK_CHARS,
        )
        # Keep the section's full heading breadcrumb on every chunk of this section.
        for chunk in chunks:
            chunk["heading"] = sec.breadcrumb[:300]
        if on_progress is not None:
            on_progress(sec.section / total)
        yield PageResult(page=sec.section, total_pages=total, chunks=chunks)
