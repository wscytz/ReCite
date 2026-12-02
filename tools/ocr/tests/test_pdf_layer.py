from __future__ import annotations

from pathlib import Path

import fitz

from tools.ocr.pdf_layer import OcrLine, OcrPage, build_searchable_pdf


def test_invisible_ocr_layer_is_searchable_and_does_not_change_pixels(
    tmp_path: Path,
) -> None:
    source = tmp_path / "scan.pdf"
    output = tmp_path / "scan-searchable.pdf"

    doc = fitz.open()
    page = doc.new_page(width=200, height=300)
    page.draw_rect(fitz.Rect(20, 60, 180, 90), color=(0.2, 0.2, 0.2), fill=(0.85, 0.85, 0.85))
    doc.save(source)
    doc.close()

    before = fitz.open(source)
    before_pixels = before.load_page(0).get_pixmap(alpha=False).samples
    before.close()

    ocr_pages = {
        1: OcrPage(
            width=1000,
            height=1500,
            lines=[
                OcrLine(
                    text="第一段 OCR 可检索文字",
                    box=[
                        [100.0, 100.0],
                        [900.0, 100.0],
                        [900.0, 200.0],
                        [100.0, 200.0],
                    ],
                    score=0.99,
                )
            ],
        )
    }
    stats = build_searchable_pdf(source, output, 1, 1, ocr_pages)

    assert stats.lines == 1
    assert stats.insert_errors == 0
    assert output.is_file()

    result = fitz.open(output)
    result_page = result.load_page(0)
    assert "第一段 OCR 可检索文字" in result_page.get_text("text")
    blocks = [block for block in result_page.get_text("blocks") if block[6] == 0]
    assert blocks
    bbox = blocks[0][:4]
    # The line maps to (20, 20)-(180, 40) in PDF coordinates. The inserted
    # glyph box must stay inside that region (it may be slightly smaller).
    assert 15 <= bbox[0] <= 25
    assert 15 <= bbox[1] <= 42
    assert bbox[2] <= 195
    assert bbox[3] <= 45

    after_pixels = result_page.get_pixmap(alpha=False).samples
    assert before_pixels == after_pixels
    result.close()
