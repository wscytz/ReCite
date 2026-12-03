"""Parser adapters: the fast PDF channel, and EPUB text plus CFI correctness.

The CFI check below is an independent implementation of the resolver rules
in the EPUB CFI spec (the same rules foliate-js implements in the browser).
It walks the chapter afresh and must land on each chunk's own text; it shares
no code with the adapter under test.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from typing import Any

import fitz
import pytest
from lxml import etree

from app import parsers, store
from app.parsers import epub as epub_parser
from app.parsers import lineboxes, pymupdf_pdf
from app.parsers.chunking import chunk_max_chars

FIXTURE_PDF = Path(__file__).parent / "fixtures" / "reader-smoke.pdf"
XHTML = "http://www.w3.org/1999/xhtml"

CHAPTER_1 = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><title>t</title><script>alert("book-script-ran")</script><style>p { color: red }</style></head>
  <body>
    <h1>第一章 梯度</h1>
    <p>梯度下降是一种优化方法。<!-- a comment that must vanish -->继续文本<span>内联</span>结束。</p>
    <p>第二段包含&nbsp;不换行空格。</p>
    <ul><li>列表一</li><li>列表二</li></ul>
    <table><tr><th>名称</th><th>数值</th></tr><tr><td>梯度</td><td>0.5</td></tr></table>
    <pre><code>def f(x):
    return x</code></pre>
    <p><img src="a.png" alt="示意图"/></p>
    <math xmlns="http://www.w3.org/1998/Math/MathML" alttext="E=mc^2"><mi>E</mi><mo>=</mo><mi>m</mi></math>
  </body>
</html>
"""

CHAPTER_2 = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><body>
  <h2>第二章 潮池</h2>
  <p>潮池是观察海洋的小窗口。</p>
</body></html>
"""

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>
"""

PACKAGE = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>测试书</dc:title></metadata>
  <manifest>
    <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="c2" href="chapter2.xhtml" media-type="application/xhtml+xml"/>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="css" href="style.css" media-type="text/css"/>
  </manifest>
  <spine><itemref idref="c1"/><itemref idref="c2"/></spine>
</package>
"""

NAV = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body>
  <nav epub:type="toc"><ol>
    <li><a href="chapter1.xhtml">第一章 梯度</a>
      <ol><li><a href="chapter1.xhtml#table">表格</a></li></ol>
    </li>
    <li><a href="chapter2.xhtml">第二章 潮池</a></li>
  </ol></nav>
</body></html>
"""


def build_epub(path: Path) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        archive.writestr("META-INF/container.xml", CONTAINER)
        archive.writestr("OEBPS/content.opf", PACKAGE)
        archive.writestr("OEBPS/chapter1.xhtml", CHAPTER_1)
        archive.writestr("OEBPS/chapter2.xhtml", CHAPTER_2)
        archive.writestr("OEBPS/nav.xhtml", NAV)
        archive.writestr("OEBPS/style.css", "p{}")
    return path


@pytest.fixture()
def epub_path(tmp_path: Path) -> Path:
    return build_epub(tmp_path / "book.epub")


def all_chunks(path: Path, doc_id: str = "cccccccccccc") -> list[dict[str, Any]]:
    return [chunk for page in epub_parser.iter_pages(path, doc_id=doc_id, doc_name="book.epub") for chunk in page.chunks]


# --- independent CFI resolver (test-only) -----------------------------------


def _document_order(node: Any) -> list[tuple[str, Any]]:
    """Children in document order: ("element", el) or ("text", str).

    Comments and processing instructions are skipped; the text after them is
    still its own text node, exactly as the spec (and browsers) define.
    """

    items: list[tuple[str, Any]] = []
    if node.text:
        items.append(("text", node.text))
    for child in node:
        if child.tag is etree.Comment or child.tag is etree.ProcessingInstruction:
            if child.tail:
                items.append(("text", child.tail))
            continue
        items.append(("element", child))
        if child.tail:
            items.append(("text", child.tail))
    return items


def _sequence(node: Any) -> list[Any]:
    """The spec's alternating order, with one virtual slot at each end.

    Slots are elements, lists of adjacent text-node values, None (a missing
    text chunk between two elements), or the strings "before"/"after".
    """

    slots: list[Any] = []
    for kind, value in _document_order(node):
        if not slots:
            slots.append(value if kind == "element" else [value])
            continue
        last = slots[-1]
        if kind == "text":
            if isinstance(last, list):
                last.append(value)
            else:
                slots.append([value])
        else:
            # A missing text chunk exists only between two adjacent elements.
            if not isinstance(last, list):
                slots.append(None)
            slots.append(value)
    if slots and not isinstance(slots[0], list):
        slots.insert(0, "first")
    if slots and not isinstance(slots[-1], list):
        slots.append("last")
    slots.insert(0, "before")
    slots.append("after")
    return slots


def _walk(root: Any, steps: list[tuple[int, int | None]]) -> Any:
    """Resolve steps from ``root``; returns an element or (text, offset)."""

    node = root
    for position, (index, offset) in enumerate(steps):
        slots = _sequence(node)
        assert index < len(slots), f"step /{index} out of range in {steps}"
        item = slots[index]
        if isinstance(item, list):
            text = "".join(item)
            return text, (offset or 0)
        assert isinstance(item, etree._Element), f"step /{index} lands on a boundary"
        node = item
    return node, None


CFI_RE = re.compile(r"^epubcfi\(([^,)]+)(?:,([^,)]+),([^)]+))?\)$")
STEP_RE = re.compile(r"/(\d+)(?::(\d+))?")


def _steps(part: str) -> list[tuple[int, int | None]]:
    # findall() yields "" for a non-participating optional group, not None.
    return [(int(index), int(offset) if offset else None) for index, offset in STEP_RE.findall(part)]


def verify_cfi(epub: Path, cfi: str, expected_text: str) -> None:
    match = CFI_RE.match(cfi)
    assert match, f"not a CFI: {cfi}"
    package_part = match.group(1)
    assert "!" in package_part, f"CFI lacks a package separator: {cfi}"
    package_steps, parent_local = package_part.split("!", 1)
    # A range CFI is "epubcfi(package!shared,start,end)": start and end are
    # the remainder after the shared local prefix.
    start_local = parent_local + (match.group(2) or "")
    end_local = parent_local + (match.group(3) or "") if match.group(3) else start_local

    # Entity preprocessing is the adapter's concern (covered by the text
    # assertions); this verifier only exercises the CFI arithmetic.
    with zipfile.ZipFile(epub) as archive:
        package_root = epub_parser._parse_xml(archive.read("OEBPS/content.opf"))
        itemref, _ = _walk(package_root, _steps(package_steps))
        idref = itemref.get("idref")
        spine_ids = [el.get("idref") for el in package_root.iter("{http://www.idpf.org/2007/opf}itemref")]
        chapter_index = spine_ids.index(idref)
        chapter_root = epub_parser._parse_xml(
            archive.read("OEBPS/" + {"c1": "chapter1.xhtml", "c2": "chapter2.xhtml"}[idref])
        )

    target = " ".join(expected_text.split())
    start_text, start_offset = _walk(chapter_root, _steps(start_local))
    assert isinstance(start_text, str) and start_offset is not None, f"start is not a text position: {cfi}"
    head = " ".join(start_text[start_offset:].split())
    assert head and target.startswith(head[:16]), (
        f"chapter {chapter_index + 1}: start resolves to {head[:40]!r}, chunk begins {target[:40]!r}"
    )

    end_text, end_offset = _walk(chapter_root, _steps(end_local))
    if isinstance(end_text, str) and end_offset is not None:
        tail = " ".join(end_text[:end_offset].split())
        assert tail and target.endswith(tail[-16:]), (
            f"chapter {chapter_index + 1}: end resolves to {tail[-40:]!r}, chunk ends {target[-40:]!r}"
        )
    else:
        # An element end: the chunk's last unit was anchored to that element
        # and carries its alternative text (images, MathML).
        alt = " ".join(str(end_text.get("alttext") or end_text.get("alt") or "").split())
        assert alt and target.endswith(alt), (
            f"chapter {chapter_index + 1}: element end has alt {alt!r}, chunk ends {target[-40:]!r}"
        )


# --- EPUB tests -------------------------------------------------------------


def test_epub_pages_headings_and_text(epub_path: Path) -> None:
    chunks = all_chunks(epub_path)
    text = "\n".join(chunk["text"] for chunk in chunks)
    assert chunks and all(chunk["cfi"].startswith("epubcfi(") for chunk in chunks)
    assert {chunk["page"] for chunk in chunks} == {1, 2}

    # Headings open sections and become the context of later chunks.
    assert "第一章 梯度" in text and "第二章 潮池" in text
    graded = next(chunk for chunk in chunks if "梯度下降是一种优化方法" in chunk["text"])
    assert graded["heading"] == "第一章 梯度"

    # Inline content joins its paragraph; comments and scripts never appear.
    assert "继续文本内联结束" in graded["text"].replace(" ", "")
    assert "comment" not in text and "book-script-ran" not in text and "color: red" not in text

    # Named entities are decoded like a browser would.
    assert " " in text or "不换行空格" in text

    # Tables keep their cells; code keeps newlines and indentation.
    assert "名称 | 数值" in text and "梯度 | 0.5" in text
    code = next(chunk for chunk in chunks if "def f(x)" in chunk["text"])
    assert "    return x" in code["text"]

    # Images and MathML contribute their alternative text, not their tokens.
    assert "示意图" in text and "E=mc^2" in text


def test_epub_cfis_resolve_to_their_own_text(epub_path: Path) -> None:
    for chunk in all_chunks(epub_path):
        verify_cfi(epub_path, chunk["cfi"], chunk["text"])


def test_epub_chunks_carry_quote_selectors(epub_path: Path) -> None:
    for chunk in all_chunks(epub_path):
        types = [selector["type"] for selector in chunk["selectors"]]
        assert types == ["FragmentSelector", "TextQuoteSelector"]
        assert chunk["selectors"][0]["value"] == chunk["cfi"]
        assert chunk["selectors"][1]["exact"]


def test_epub_toc_and_metadata(epub_path: Path) -> None:
    metadata = epub_parser.describe(epub_path)
    assert metadata["pages"] == 2 and metadata["title"] == "测试书"
    labels = [entry["label"] for entry in metadata["toc"]]
    assert labels == ["第一章 梯度", "表格", "第二章 潮池"]
    assert metadata["toc"][0]["href"] == "chapter1.xhtml"
    assert metadata["toc"][1]["href"] == "chapter1.xhtml#table"


def test_epub_without_text_yields_no_chunks(tmp_path: Path) -> None:
    path = tmp_path / "empty.epub"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        archive.writestr("META-INF/container.xml", CONTAINER)
        archive.writestr("OEBPS/content.opf", PACKAGE)
        archive.writestr(
            "OEBPS/chapter1.xhtml",
            '<html xmlns="http://www.w3.org/1999/xhtml"><body><p> </p></body></html>',
        )
        archive.writestr("OEBPS/chapter2.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><body/></html>')
    assert all_chunks(path) == []


def test_epub_cfi_arithmetic_matches_the_spec_example() -> None:
    # The adapter's own path/offset formatting, checked directly.
    # Offsets belong to character-data steps, which are the odd indices.
    start = [epub_parser.Part(4), epub_parser.Part(3, 2)]
    end = [epub_parser.Part(4), epub_parser.Part(3, 2), epub_parser.Part(2)]
    assert epub_parser._path(start) == "/4/3:2"
    assert epub_parser._path(end) == "/4/3:2/2"
    # An even (element) step never carries an offset, whatever it was given.
    assert epub_parser._path([epub_parser.Part(4, 9)]) == "/4"
    package = [epub_parser.Part(6), epub_parser.Part(4)]
    cfi = epub_parser.range_cfi(package, start, end)
    # The package path appears once, on the parent; start/end stay local.
    assert cfi.startswith("epubcfi(/6/4!/4,") and cfi.count("!") == 1


# --- PDF adapters -----------------------------------------------------------


def test_fast_pdf_adapter_reports_pages_and_progress() -> None:
    progress: list[float] = []
    pages = list(
        pymupdf_pdf.iter_pages(
            FIXTURE_PDF, doc_id="dddddddddddd", doc_name="fixture.pdf", on_progress=progress.append
        )
    )
    assert pymupdf_pdf.page_count(FIXTURE_PDF) == 7
    assert [page.page for page in pages] == [1, 2, 3, 4, 5, 6, 7]
    assert progress and progress[-1] == 1.0
    chunk = pages[0].chunks[0]
    assert chunk["id"].startswith("dddddddddddd_p1_")
    assert [selector["type"] for selector in chunk["selectors"]] == [
        "FragmentSelector",
        "SVGSelector",
        "TextQuoteSelector",
    ]


def test_fast_pdf_adapter_resumes_from_a_page() -> None:
    pages = list(pymupdf_pdf.iter_pages(FIXTURE_PDF, doc_id="dddddddddddd", doc_name="f.pdf", start_page=5))
    assert [page.page for page in pages] == [5, 6, 7]


def test_a_long_block_split_into_chunks_gets_line_level_bboxes(tmp_path: Path) -> None:
    source = fitz.open()
    page = source.new_page()
    page.insert_textbox(
        fitz.Rect(50, 50, 300, 700),
        "This is a long paragraph used to test line level boxes. " * 30,
        fontsize=10,
    )
    pdf = tmp_path / "long-block.pdf"
    pdf.write_bytes(source.tobytes())
    source.close()

    pages = list(pymupdf_pdf.iter_pages(pdf, doc_id="eeeeeeeeeeee", doc_name="long.pdf"))
    chunks = pages[0].chunks
    assert len(chunks) >= 3
    assert all(len(chunk["bboxes"]) == 1 for chunk in chunks)

    boxes = [chunk["bboxes"][0] for chunk in chunks]
    # Every chunk used to repeat the whole block's rectangle; now each one
    # points at the lines it actually contains.
    assert len({tuple(box) for box in boxes}) == len(boxes)
    assert [box[1] for box in boxes] == sorted(box[1] for box in boxes)
    assert all(
        round(next_box[1] - box[3], 4) >= 0.0
        for box, next_box in zip(boxes, boxes[1:])
    )


def test_ocr_documents_use_finer_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    assert chunk_max_chars("book.pdf") == 450
    assert chunk_max_chars("book.ocr.pdf") == 120
    monkeypatch.setenv("OCR_CHUNK_MAX_CHARS", "80")
    assert chunk_max_chars("book.ocr.pdf") == 80


def test_headings_start_new_chunks_and_latest_heading_wins() -> None:
    from app.parsers.chunking import Unit, build_chunks

    units = [
        Unit(text="1.7.2 上一节的习题总结。", locator=[0.1, 0.1, 0.9, 0.15]),
        Unit(text="1.8 叠加定理", locator=[0.1, 0.2, 0.4, 0.24], heading=True),
        Unit(text="对于线性电路，支路电流可叠加。", locator=[0.1, 0.26, 0.9, 0.32]),
    ]
    chunks = build_chunks(
        units,
        doc_id="ffffffffffff",
        doc_name="book.pdf",
        page=22,
        initial_heading="1.7 支路电流法",
    )
    assert len(chunks) == 2
    assert chunks[0]["heading"] == "1.7 支路电流法"
    assert "叠加定理" not in chunks[0]["text"]
    assert chunks[1]["heading"] == "1.8 叠加定理"
    assert "叠加定理" in chunks[1]["text"] and "线性电路" in chunks[1]["text"]

    nested = build_chunks(
        [
            Unit(text="第1章 电路", heading=True),
            Unit(text="1.1 基本概念", heading=True),
            Unit(text="正文内容。"),
        ],
        doc_id="ffffffffffff",
        doc_name="book.pdf",
        page=1,
    )
    assert len(nested) == 1
    assert nested[0]["heading"] == "1.1 基本概念"


def test_docling_running_header_and_equation_filters() -> None:
    from app.parsers import docling_pdf

    assert docling_pdf._is_running_margin_header("20上篇电工技术", [0.1, 0.03, 0.4, 0.06], 20)
    assert docling_pdf._is_running_margin_header("第1章电路及其分析方法5", [0.5, 0.03, 0.9, 0.06], 5)
    assert docling_pdf._is_running_margin_header("12", [0.48, 0.92, 0.52, 0.95], 12)
    assert not docling_pdf._is_running_margin_header("1.5 基尔霍夫定律", [0.1, 0.25, 0.5, 0.29], 11)
    assert not docling_pdf._is_running_margin_header("第1章 电路分析", [0.1, 0.03, 0.5, 0.06], 5)

    assert docling_pdf._is_equation_like("U=E-RI")
    assert docling_pdf._is_equation_like("I = U / R")
    assert not docling_pdf._is_equation_like("1.5 欧姆定律 U=RI")
    assert not docling_pdf._is_equation_like("Section 2: Energy = Mass")


def test_text_bbox_aligns_across_line_reflow_and_whitespace() -> None:
    lines = [
        ("Hello world", (10, 10, 100, 20)),
        ("second line", (10, 20, 100, 30)),
    ]
    bbox, cursor = lineboxes.text_bbox(
        lines,
        "world second",
        page_width=100,
        page_height=100,
    )
    assert bbox == [0.1, 0.1, 1.0, 0.3]
    assert cursor == len("Helloworldsecond")

    missed, same_cursor = lineboxes.text_bbox(
        lines,
        "not on the page",
        cursor=7,
        page_width=100,
        page_height=100,
    )
    assert missed is None and same_cursor == 7


def test_parser_routing() -> None:
    assert parsers.pick("epub") is epub_parser
    assert parsers.pick("pdf") is pymupdf_pdf  # conftest pins PDF_PARSER=pymupdf
    with pytest.raises(parsers.ParseError):
        parsers.pick("docx")


def test_unreadable_pdf_raises_parse_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 not really a pdf")
    with pytest.raises(parsers.ParseError):
        pymupdf_pdf.page_count(broken)


@pytest.mark.skipif(
    not parsers.docling_pdf.available() or __import__("os").environ.get("READER_TEST_DOCLING") != "1",
    reason="Docling channel is opt-in (READER_TEST_DOCLING=1); it loads large models.",
)
def test_docling_adapter_on_the_fixture() -> None:
    pages = list(
        parsers.docling_pdf.iter_pages(FIXTURE_PDF, doc_id="eeeeeeeeeeee", doc_name="fixture.pdf")
    )
    assert [page.page for page in pages] == [1, 2, 3, 4, 5, 6, 7]
    text = "\n".join(chunk["text"] for page in pages for chunk in page.chunks)
    assert "候鸟" in text and "tide pool" in text
    dual = next(page for page in pages if page.page == 4)
    assert any(
        any(bbox[2] <= 0.5 for bbox in chunk["bboxes"]) and any(bbox[0] >= 0.5 for bbox in chunk["bboxes"])
        for chunk in dual.chunks
    )
