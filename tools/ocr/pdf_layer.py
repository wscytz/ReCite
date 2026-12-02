"""Write an invisible OCR text layer over a page range of a scanned PDF.

This module intentionally has no PaddleOCR dependency. It only knows how to map
line-level OCR polygons (in rendered-image pixel coordinates) onto PDF page
coordinates and insert invisible, searchable text.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import fitz


@dataclass(slots=True)
class OcrLine:
    text: str
    box: list[list[float]]
    score: float = 0.0

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "OcrLine":
        box = value.get("box") or []
        points: list[list[float]] = []
        for point in box:
            if isinstance(point, (list, tuple)) and len(point) >= 2:
                points.append([float(point[0]), float(point[1])])
        return cls(
            text=str(value.get("text", "")),
            box=points,
            score=float(value.get("score", 0.0)),
        )


@dataclass(slots=True)
class OcrPage:
    width: int
    height: int
    lines: list[OcrLine] = field(default_factory=list)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "OcrPage":
        return cls(
            width=int(value.get("width", 0)),
            height=int(value.get("height", 0)),
            lines=[OcrLine.from_dict(line) for line in value.get("lines", [])],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "lines": [
                {"text": line.text, "box": line.box, "score": line.score}
                for line in self.lines
            ],
        }


@dataclass(slots=True)
class LayerStats:
    pages: int = 0
    lines: int = 0
    skipped_lines: int = 0
    insert_errors: int = 0


def build_searchable_pdf(
    source_pdf: str | Path,
    output_pdf: str | Path,
    start_page: int,
    end_page: int,
    pages: dict[int, OcrPage],
    *,
    font_name: str = "china-s",
    min_font_size: float = 2.5,
    max_font_size: float = 24.0,
) -> LayerStats:
    """Copy ``start_page..end_page`` and add invisible OCR text to each page.

    OCR line polygons are relative to the rendered page image. They are scaled
    to the PDF page rectangle, so both full-page scans and scans with margins
    are supported.
    """

    source_path = Path(source_pdf)
    output_path = Path(output_pdf)
    if source_path.resolve() == output_path.resolve():
        raise ValueError("output PDF must be different from the source PDF")
    if start_page < 1 or end_page < start_page:
        raise ValueError("page range must satisfy 1 <= start <= end")

    source = fitz.open(source_path)
    output = fitz.open()
    stats = LayerStats(pages=end_page - start_page + 1)

    try:
        if end_page > source.page_count:
            raise ValueError(
                f"end page {end_page} is outside the PDF (1..{source.page_count})"
            )

        output.insert_pdf(source, from_page=start_page - 1, to_page=end_page - 1)
        for output_index, source_page_number in enumerate(
            range(start_page, end_page + 1)
        ):
            page_data = pages.get(source_page_number)
            if not page_data or page_data.width <= 0 or page_data.height <= 0:
                continue
            _insert_page_text(
                output.load_page(output_index),
                page_data,
                stats,
                font_name=font_name,
                min_font_size=min_font_size,
                max_font_size=max_font_size,
            )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = output_path.with_name(output_path.stem + ".tmp.pdf")
        output.save(temporary, garbage=4, deflate=True)
        os.replace(temporary, output_path)
    finally:
        output.close()
        source.close()
        temporary = output_path.with_name(output_path.stem + ".tmp.pdf")
        temporary.unlink(missing_ok=True)

    return stats


def _insert_page_text(
    page: fitz.Page,
    data: OcrPage,
    stats: LayerStats,
    *,
    font_name: str,
    min_font_size: float,
    max_font_size: float,
) -> None:
    page_rect = page.rect
    for line in data.lines:
        text = " ".join(line.text.split())
        if not text or not line.box:
            stats.skipped_lines += 1
            continue

        xs = [point[0] / data.width for point in line.box]
        ys = [point[1] / data.height for point in line.box]
        x0 = page_rect.x0 + max(0.0, min(1.0, min(xs))) * page_rect.width
        x1 = page_rect.x0 + max(0.0, min(1.0, max(xs))) * page_rect.width
        y0 = page_rect.y0 + max(0.0, min(1.0, min(ys))) * page_rect.height
        y1 = page_rect.y0 + max(0.0, min(1.0, max(ys))) * page_rect.height

        if x1 <= x0 or y1 <= y0:
            stats.skipped_lines += 1
            continue

        font_size = max(min_font_size, min(max_font_size, (y1 - y0) * 0.72))
        # Keep the inserted line inside its OCR box. Otherwise extraction would
        # produce a bbox wider than the actual scan and citation highlights drift.
        try:
            text_width = fitz.get_text_length(
                text, fontname=font_name, fontsize=font_size
            )
        except Exception:
            text_width = 0.0
        available_width = max(0.0, x1 - x0)
        if text_width > 0 and available_width > 0 and text_width > available_width:
            font_size = max(
                min_font_size,
                font_size * (available_width / text_width) * 0.97,
            )
        baseline = y1 - font_size * 0.18

        try:
            page.insert_text(
                (x0, baseline),
                text,
                fontname=font_name,
                fontsize=font_size,
                color=(0, 0, 0),
                render_mode=3,  # invisible but selectable/searchable
            )
            stats.lines += 1
        except Exception:
            # A rare unsupported glyph should not abort a whole book.
            stats.insert_errors += 1
