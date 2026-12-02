"""Offline OCR preprocessor for scanned PDFs.

The output is an ordinary PDF: original page images are preserved, and each OCR
line is added as invisible, selectable text. The existing reader can upload the
result without knowing OCR exists. Formula/table transcription is approximate;
keep image Snip for visual content.

Usage (Python 3.11, OCR dependencies installed):

    python -m tools.ocr.ocr_scan book.pdf -o chapter.pdf \
        --start 19 --end 30 --ocr-json chapter.ocr.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

# PaddlePaddle 2.6.2 segfaults during inference on this macOS arm64 setup.
# PaddlePaddle 3.3.1 works with PaddleOCR 2.10 when oneDNN is disabled.
os.environ.setdefault("FLAGS_use_mkldnn", "0")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

try:
    import cv2
    import fitz
    import numpy as np
    from paddleocr import PaddleOCR
except ImportError as exc:  # pragma: no cover - environment-specific guidance
    raise SystemExit(
        "OCR dependencies are missing. Create a Python 3.11 environment and run:\n"
        "  .venv-ocr/bin/pip install -r tools/ocr/requirements.lock\n"
        f"Original error: {exc}"
    ) from exc

try:
    from tools.ocr.pdf_layer import OcrLine, OcrPage, build_searchable_pdf
except ModuleNotFoundError:  # direct script execution from tools/ocr
    from pdf_layer import OcrLine, OcrPage, build_searchable_pdf  # type: ignore


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "OCR a page range of a scanned PDF and write a searchable copy with "
            "invisible text. Original page images are preserved."
        )
    )
    parser.add_argument("input", type=Path, help="Source scanned PDF")
    parser.add_argument("-o", "--output", type=Path, required=True, help="Output PDF")
    parser.add_argument("--start", type=int, default=1, help="First page (1-based)")
    parser.add_argument("--end", type=int, default=None, help="Last page (inclusive)")
    parser.add_argument(
        "--scale",
        type=float,
        default=4.0,
        help="PDF render scale for OCR (default: 4.0; about 300 DPI)",
    )
    parser.add_argument(
        "--det-limit",
        type=int,
        default=1600,
        help="PaddleOCR detector long-side limit (default: 1600)",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=0.5,
        help="Drop recognized lines below this confidence (default: 0.5)",
    )
    parser.add_argument("--lang", default="ch", help="PaddleOCR language (default: ch)")
    parser.add_argument(
        "--threads",
        type=int,
        default=1,
        help="PaddleOCR CPU threads (default: 1; higher is not always faster)",
    )
    parser.add_argument(
        "--font",
        default="china-s",
        help="PyMuPDF built-in font for the invisible layer (default: china-s)",
    )
    parser.add_argument(
        "--ocr-json",
        type=Path,
        default=None,
        help="Optional OCR cache/resume JSON. Existing compatible pages are reused.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    source = args.input.expanduser().resolve()
    output = args.output.expanduser().resolve()
    if not source.is_file():
        print(f"ERROR: input PDF not found: {source}", file=sys.stderr)
        return 2
    if source == output:
        print("ERROR: output must differ from input", file=sys.stderr)
        return 2

    doc = fitz.open(source)
    try:
        total_pages = doc.page_count
    finally:
        doc.close()

    end_page = args.end if args.end is not None else total_pages
    if args.start < 1 or end_page < args.start or end_page > total_pages:
        print(
            f"ERROR: invalid page range {args.start}-{end_page}; PDF has 1-{total_pages}",
            file=sys.stderr,
        )
        return 2

    meta = {
        "version": 1,
        "source": str(source),
        "source_size": source.stat().st_size,
        "source_mtime_ns": source.stat().st_mtime_ns,
        "start": args.start,
        "end": end_page,
        "scale": args.scale,
        "det_limit": args.det_limit,
        "min_score": args.min_score,
        "lang": args.lang,
        "font": args.font,
    }

    pages: dict[int, OcrPage] = {}
    if args.ocr_json and args.ocr_json.exists():
        pages = _load_cache(args.ocr_json, meta)
        if pages:
            print(
                f"resume: {len(pages)} cached page(s) from {args.ocr_json}",
                flush=True,
            )

    missing_pages = [
        page_number
        for page_number in range(args.start, end_page + 1)
        if page_number not in pages
    ]

    if missing_pages:
        print(
            f"OCR range {args.start}-{end_page}: {len(missing_pages)} page(s) missing; "
            "initializing PP-OCRv4 mobile...",
            flush=True,
        )
        started = time.time()
        try:
            ocr = PaddleOCR(
                use_angle_cls=False,
                lang=args.lang,
                show_log=False,
                det_limit_side_len=args.det_limit,
                det_limit_type="max",
                enable_mkldnn=False,
                cpu_threads=args.threads,
                use_mp=False,
                drop_score=args.min_score,
            )
        except Exception as exc:
            print(f"ERROR: could not initialize PaddleOCR: {exc}", file=sys.stderr)
            return 1

        print(f"initialized in {time.time() - started:.2f}s", flush=True)
        pages = _ocr_pages(
            source=source,
            pages=pages,
            missing_pages=missing_pages,
            ocr=ocr,
            args=args,
            meta=meta,
            cache_path=args.ocr_json,
        )
        if not pages:
            print("ERROR: no OCR pages were produced", file=sys.stderr)
            return 1
    else:
        print(f"all {len(pages)} page(s) are cached; skipping OCR", flush=True)

    print(f"building searchable PDF: {output}", flush=True)
    stats = build_searchable_pdf(
        source,
        output,
        args.start,
        end_page,
        pages,
        font_name=args.font,
    )
    if args.ocr_json and pages:
        _save_cache(args.ocr_json, meta, pages)

    text_chars = _extracted_text_chars(output)
    size_mb = output.stat().st_size / 1024 / 1024
    print(
        "done: "
        f"{stats.pages} pages, {stats.lines} OCR lines inserted, "
        f"{stats.skipped_lines} skipped, {stats.insert_errors} insertion errors; "
        f"extracted text {text_chars} chars; {size_mb:.1f} MB",
        flush=True,
    )
    if stats.insert_errors:
        print(
            "WARNING: some OCR lines could not be encoded with the selected font.",
            file=sys.stderr,
        )
    if not text_chars:
        print(
            "WARNING: output has no extractable text; the PDF may be blank or OCR failed.",
            file=sys.stderr,
        )
    if size_mb > 60:
        print(
            "WARNING: output is over the reader's 60 MB upload limit. "
            "Use a narrower --start/--end range or split the PDF.",
            file=sys.stderr,
        )
    return 0


def _ocr_pages(
    *,
    source: Path,
    pages: dict[int, OcrPage],
    missing_pages: list[int],
    ocr: Any,
    args: argparse.Namespace,
    meta: dict[str, Any],
    cache_path: Path | None,
) -> dict[int, OcrPage]:
    source_doc = fitz.open(source)
    try:
        for index, page_number in enumerate(missing_pages, start=1):
            page = source_doc.load_page(page_number - 1)
            pix = page.get_pixmap(
                matrix=fitz.Matrix(args.scale, args.scale),
                alpha=False,
            )
            rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                pix.height, pix.width, 3
            )
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            started = time.time()
            try:
                result = ocr.ocr(bgr, cls=False)
                raw_lines = result[0] if result else []
                lines: list[OcrLine] = []
                for entry in raw_lines or []:
                    if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                        continue
                    box, pair = entry
                    if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                        continue
                    text = str(pair[0]).strip()
                    score = float(pair[1])
                    if text and score >= args.min_score:
                        lines.append(
                            OcrLine(
                                text=text,
                                box=[[float(x), float(y)] for x, y in box],
                                score=score,
                            )
                        )
                pages[page_number] = OcrPage(
                    width=pix.width,
                    height=pix.height,
                    lines=lines,
                )
                elapsed = time.time() - started
                print(
                    f"[{index}/{len(missing_pages)}] source page {page_number}: "
                    f"{len(lines)} lines in {elapsed:.2f}s",
                    flush=True,
                )
            except Exception as exc:
                print(
                    f"WARNING: OCR failed on page {page_number}: {exc}",
                    file=sys.stderr,
                )
                # Do not persist a failed page as a successful empty result;
                # a later run with the same cache should retry it.
            if cache_path:
                _save_cache(cache_path, meta, pages)
    finally:
        source_doc.close()
    return pages


def _load_cache(path: Path, expected_meta: dict[str, Any]) -> dict[int, OcrPage]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(f"warning: ignoring unreadable OCR cache: {path}", file=sys.stderr)
        return {}
    if payload.get("meta") != expected_meta:
        print(
            "warning: OCR cache settings do not match; re-running OCR",
            file=sys.stderr,
        )
        return {}
    pages: dict[int, OcrPage] = {}
    for key, value in (payload.get("pages") or {}).items():
        try:
            pages[int(key)] = OcrPage.from_dict(value)
        except (TypeError, ValueError):
            continue
    return pages


def _save_cache(
    path: Path,
    meta: dict[str, Any],
    pages: dict[int, OcrPage],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "meta": meta,
        "pages": {
            str(page_number): page.to_dict()
            for page_number, page in sorted(pages.items())
        },
    }
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _extracted_text_chars(path: Path) -> int:
    try:
        document = fitz.open(path)
        try:
            return sum(len(page.get_text("text")) for page in document)
        finally:
            document.close()
    except Exception:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
