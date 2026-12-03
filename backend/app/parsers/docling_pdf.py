"""PDF through Docling's layout model: reading order, headings, tables, code.

Heavy: torch and the layout models are imported only in this module, which
only the worker's per-job child process ever imports. The API process must
never import it.

Formulas are located and kept as positioned placeholders. Turning them into
LaTeX needs ``do_formula_enrichment`` (``DOCLING_FORMULA=true``), which costs
about 600 MB of extra models and ran roughly twelve times slower per page on
the reference machine; a Snip question covers the formula itself.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import re
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import fitz

from .. import annotations
from .base import ParseError
from .chunking import PageResult, Unit, build_chunks, chunk_max_chars, clean_text, normalize_bbox, split_long_text
from .lineboxes import page_lines, text_bbox

name = "docling"
BATCH_PAGES = 25
FORMULA_PLACEHOLDER = "（此处为公式，未转写为文本；可用「框选提问」查看）"

# Running headers and footers would otherwise repeat into every page's chunks.
_SKIPPED_LABELS = frozenset(
    {
        "page_header",
        "page_footer",
        "picture",  # carries no text; its caption is a separate item
        "inline",  # table cells, already part of the table's own text
        "document_index",
    }
)
_HEADING_LABELS = frozenset({"title", "section_header", "field_heading"})

_lock = threading.Lock()
_converter: Any = None


def available() -> bool:
    return importlib.util.find_spec("docling") is not None


def page_count(source: Path) -> int:
    from .pymupdf_pdf import page_count as fast_page_count

    return fast_page_count(source)


def iter_pages(
    source: Path,
    *,
    doc_id: str,
    doc_name: str,
    start_page: int = 1,
    on_progress=None,
) -> Iterator[PageResult]:
    converter = _get_converter()
    total = page_count(source)
    heading: str | None = None
    max_chars = chunk_max_chars(doc_name)

    try:
        fast_document = fitz.open(str(source))
    except Exception:
        fast_document = None
    line_cache: dict[int, tuple[list[tuple[str, tuple[float, ...]]], float, float]] = {}

    try:
        for batch_start in range(max(1, start_page), total + 1, BATCH_PAGES):
            batch_end = min(batch_start + BATCH_PAGES - 1, total)
            # Long PDFs are converted in ranges so peak memory stays bounded.
            result = converter.convert(
                str(source),
                page_range=(batch_start, batch_end),
                raises_on_error=False,
                progress_callback=_progress_probe(batch_start, batch_end, total, on_progress),
            )
            if result.status.name != "SUCCESS" or result.document is None:
                raise ParseError(f"版面解析失败（{result.status.name}），可改用 PDF_PARSER=pymupdf 重试。")

            units_by_page: dict[int, list[Unit]] = {}
            for item, _level in result.document.iterate_items():
                label = getattr(getattr(item, "label", None), "value", None)
                if label in _SKIPPED_LABELS or not getattr(item, "prov", None):
                    continue

                first = item.prov[0]
                page_info = result.document.pages.get(first.page_no)
                if page_info is None or not batch_start <= first.page_no <= batch_end:
                    continue

                width, height = float(page_info.size.width), float(page_info.size.height)
                bbox = _normalize(first.bbox, width, height)
                if bbox is None:
                    continue

                text = _item_text(item, result.document)
                if not text:
                    continue
                if label in _HEADING_LABELS:
                    text = clean_text(text)[:300]
                    if not text or _is_running_margin_header(text, bbox, first.page_no):
                        continue
                    units_by_page.setdefault(first.page_no, []).append(
                        Unit(text=text, locator=bbox, heading=not _is_equation_like(text))
                    )
                    continue

                verbatim = label == "code"
                cleaned = clean_text(text, verbatim=verbatim)
                pieces = split_long_text(cleaned, max_chars, verbatim=verbatim)
                lines: list[tuple[str, tuple[float, ...]]] = []
                line_width, line_height = width, height
                if len(pieces) > 1 and fast_document is not None:
                    if first.page_no not in line_cache:
                        try:
                            fast_page = fast_document.load_page(first.page_no - 1)
                            line_cache[first.page_no] = (
                                page_lines(fast_page),
                                float(fast_page.rect.width),
                                float(fast_page.rect.height),
                            )
                        except Exception:
                            line_cache[first.page_no] = ([], width, height)
                    page_lines_value, line_width, line_height = line_cache[first.page_no]
                    lines = _lines_in_bbox(page_lines_value, bbox, line_width, line_height)

                cursor = 0
                for piece in pieces:
                    if not piece:
                        continue
                    locator = bbox
                    if lines:
                        sub_bbox, cursor = text_bbox(
                            lines,
                            piece,
                            cursor=cursor,
                            page_width=line_width,
                            page_height=line_height,
                        )
                        if sub_bbox is not None:
                            locator = sub_bbox
                    units_by_page.setdefault(first.page_no, []).append(
                        Unit(text=piece, locator=locator, verbatim=verbatim)
                    )

            for page_number in range(batch_start, batch_end + 1):
                units = units_by_page.get(page_number, [])
                chunks = build_chunks(
                    units,
                    doc_id=doc_id,
                    doc_name=doc_name,
                    page=page_number,
                    locate=_locator(page_number),
                    initial_heading=heading,
                    max_chars=max_chars,
                )
                # A section opened on an earlier page still names the paragraphs here.
                if chunks and chunks[-1].get("heading"):
                    heading = str(chunks[-1]["heading"])
                yield PageResult(page=page_number, total_pages=total, chunks=chunks)
    finally:
        if fast_document is not None:
            fast_document.close()


def _lines_in_bbox(
    lines: list[tuple[str, tuple[float, ...]]],
    bbox: list[float],
    width: float,
    height: float,
) -> list[tuple[str, tuple[float, ...]]]:
    """Lines whose boxes overlap the layout item's normalized rectangle."""

    if not lines:
        return []
    left, top, right, bottom = bbox
    x0, y0, x1, y1 = left * width, top * height, right * width, bottom * height
    selected = [
        line
        for line in lines
        if line[1][2] > x0 and line[1][0] < x1 and line[1][3] > y0 and line[1][1] < y1
    ]
    return selected or lines


def _item_text(item: Any, document: Any) -> str:
    label = getattr(getattr(item, "label", None), "value", "")
    if label == "table":
        try:
            return str(item.export_to_markdown(document))
        except Exception:  # a malformed table must not sink the page
            return ""
    text = getattr(item, "text", None)
    if text and str(text).strip():
        return str(text)
    if label == "formula":
        return FORMULA_PLACEHOLDER
    return ""


def _is_running_margin_header(text: str, bbox: list[float], page_no: int) -> bool:
    """Running headers/footers often get mislabeled as section_header by layout models."""

    in_top_margin = bbox[3] <= 0.095
    in_bottom_margin = bbox[1] >= 0.905
    if not (in_top_margin or in_bottom_margin):
        return False
    compact = text.strip()
    if not compact:
        return True
    if compact.isdigit():
        return True
    page_token = str(page_no)
    return compact.startswith(page_token) or compact.endswith(page_token)


_CJK_RE = re.compile(f"[{chr(0x4E00)}-{chr(0x9FFF)}]")
_PROSE_WORD_RE = re.compile(r"[A-Za-z]{3,}")


def _is_equation_like(text: str) -> bool:
    """Short math expressions like ``U=E-RI`` should stay body text, not section headings."""

    compact = text.strip()
    if "=" not in compact or len(compact) > 48:
        return False
    return not _CJK_RE.search(compact) and not _PROSE_WORD_RE.search(compact)


def _normalize(bbox: Any, width: float, height: float) -> list[float] | None:
    if width <= 0 or height <= 0:
        return None
    origin = getattr(getattr(bbox, "coord_origin", None), "value", "TOPLEFT")
    if origin == "BOTTOMLEFT":
        # Docling reports y from the bottom up: t is the larger value.
        x0, top, x1, bottom = float(bbox.l), height - float(bbox.t), float(bbox.r), height - float(bbox.b)
    else:
        x0, top, x1, bottom = float(bbox.l), float(bbox.t), float(bbox.r), float(bbox.b)
    return normalize_bbox(x0, top, x1, bottom, width, height)


def _locator(page_number: int):
    def locate(group: list[Unit]) -> dict[str, Any]:
        bboxes: list[list[float]] = []
        for unit in group:
            if unit.locator not in bboxes:
                bboxes.append(unit.locator)
        return {"bboxes": bboxes, "selectors": annotations.pdf_selectors(page_number, bboxes)}

    return locate


def _progress_probe(batch_start: int, batch_end: int, total: int, on_progress):
    """Report overall progress while a batch converts."""

    if on_progress is None:
        return None
    seen = 0

    def callback(progress: Any) -> None:
        nonlocal seen
        if getattr(progress, "kind", "") == "page_completed":
            seen += 1
            on_progress(min(1.0, (batch_start - 1 + seen) / max(total, 1)))

    return callback


def _get_converter() -> Any:
    global _converter
    with _lock:
        if _converter is not None:
            return _converter

        from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption

        # Docling logs every model load and page at INFO.
        for name in ("docling", "docling_core", "easyocr", "transformers"):
            logging.getLogger(name).setLevel(logging.WARNING)

        options = PdfPipelineOptions()
        options.do_table_structure = True
        options.do_ocr = False  # scanned PDFs go through tools/ocr first
        options.do_formula_enrichment = _env_flag("DOCLING_FORMULA")
        options.do_code_enrichment = False
        options.generate_page_images = False
        options.document_timeout = float(os.environ.get("DOCLING_TIMEOUT_SECONDS", "1800"))
        options.accelerator_options = AcceleratorOptions(
            num_threads=int(os.environ.get("DOCLING_THREADS", "8")),
            # AUTO lets each model pick; the formula model has no MPS build.
            device=AcceleratorDevice.AUTO,
        )
        _converter = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
        )
        return _converter


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}
