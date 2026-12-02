"""Regression guards for the two fragile backend contracts.

Run from the backend directory:

    cd backend && .venv/bin/python -m pytest tests -q
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import fitz
import pytest

from app import ingest, retrieval, store

FIXTURE_PDF = Path(__file__).parent / "fixtures" / "reader-smoke.pdf"
DOC_ID = "a1b2c3d4e5f6"
DOC_NAME = "reader-smoke.pdf"
MAX_COORDINATE_DECIMALS = 4
DUAL_COLUMN_PAGE = 4


@pytest.fixture(scope="module")
def pdf_bytes() -> bytes:
    assert FIXTURE_PDF.is_file(), f"Missing fixture: {FIXTURE_PDF}"
    return FIXTURE_PDF.read_bytes()


@pytest.fixture(scope="module")
def parsed(pdf_bytes: bytes) -> tuple[list[dict[str, Any]], int]:
    return ingest.extract_chunks(pdf_bytes, DOC_ID, DOC_NAME)


@pytest.fixture()
def temp_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pdf_bytes: bytes,
    parsed: tuple[list[dict[str, Any]], int],
) -> Any:
    """Persist the fixture into a throwaway store, never backend/data/docs."""

    docs_dir = tmp_path / "docs"
    monkeypatch.setattr(store, "DOCS_DIR", docs_dir)

    chunks, page_count = parsed
    store.save_document(
        doc_id=DOC_ID,
        pdf_bytes=pdf_bytes,
        meta={
            "id": DOC_ID,
            "name": DOC_NAME,
            "kind": "textbook",
            "pages": page_count,
            "chunk_count": len(chunks),
            "size": len(pdf_bytes),
            "created_at": "2026-01-01T00:00:00Z",
        },
        chunks=chunks,
    )
    retrieval._cache.clear()
    try:
        yield docs_dir
    finally:
        retrieval._cache.clear()


def test_extract_chunks_are_page_local_with_per_block_bboxes(
    pdf_bytes: bytes,
    parsed: tuple[list[dict[str, Any]], int],
) -> None:
    chunks, page_count = parsed

    assert 5 <= page_count <= 8
    assert chunks

    # Whitespace-insensitive text per page, used to prove every chunk came
    # from its own page rather than a merge across pages.
    source = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        page_text = {
            page_number: re.sub(
                r"\s+",
                "",
                "".join(
                    str(block[4])
                    for block in source[page_number - 1].get_text("blocks")
                    if int(block[6]) == 0
                ),
            )
            for page_number in range(1, page_count + 1)
        }
    finally:
        source.close()

    ids_by_page: dict[int, list[str]] = defaultdict(list)

    for chunk in chunks:
        page = chunk["page"]
        assert 1 <= page <= page_count
        assert chunk["doc_id"] == DOC_ID
        assert chunk["doc_name"] == DOC_NAME

        # Chunk ids are page-local: the ordinal restarts at 0 on every page.
        assert chunk["id"] == f"{DOC_ID}_p{page}_{len(ids_by_page[page])}"
        ids_by_page[page].append(chunk["id"])

        bboxes = chunk["bboxes"]
        assert bboxes, f"Chunk {chunk['id']} has no bbox"
        for bbox in bboxes:
            assert len(bbox) == 4
            for value in bbox:
                assert isinstance(value, float)
                assert 0.0 <= value <= 1.0
                assert value == round(value, MAX_COORDINATE_DECIMALS)
            x0, y0, x1, y1 = bbox
            assert x0 < x1 and y0 < y1

        normalized_text = re.sub(r"\s+", "", chunk["text"])
        assert normalized_text
        assert normalized_text in page_text[page], (
            f"Chunk {chunk['id']} contains text that is not on page {page}"
        )

    assert set(ids_by_page) == set(range(1, page_count + 1))

    # Adjacent paragraphs are merged for retrieval while keeping one bbox per
    # source block.
    assert any(len(chunk["bboxes"]) > 1 for chunk in chunks)

    # The dual-column page must keep narrow left/right boxes instead of one
    # rectangle spanning the gutter.
    two_column_chunks = [chunk for chunk in chunks if chunk["page"] == DUAL_COLUMN_PAGE]
    assert two_column_chunks
    assert any(
        any(bbox[2] <= 0.5 for bbox in chunk["bboxes"])
        and any(bbox[0] >= 0.5 for bbox in chunk["bboxes"])
        for chunk in two_column_chunks
    ), "Dual-column page should retain separate left- and right-column boxes"


def test_bm25_retrieval_is_stable_and_page_accurate(temp_store: Path) -> None:
    # The fixture persisted into tmp_path, so retrieval cannot touch the real
    # backend/data/docs directory.
    assert store.DOCS_DIR == temp_store
    assert (temp_store / DOC_ID / store.CHUNKS_FILENAME).is_file()

    cases: list[tuple[str, int, str, tuple[str, ...]]] = [
        ("候鸟迁徙", 5, f"{DOC_ID}_p5_0", ("候鸟", "迁徙")),
        ("tide pool", 6, f"{DOC_ID}_p6_0", ("tide pool",)),
    ]

    for query, expected_page, expected_id, anchors in cases:
        first = retrieval.retrieve_top_chunks(DOC_ID, query, top_k=3)
        # A second call exercises the cached index and must rank identically.
        second = retrieval.retrieve_top_chunks(DOC_ID, query, top_k=3)

        assert first, f"No retrieval result for {query!r}"
        assert first[0]["doc_id"] == DOC_ID
        assert first[0]["page"] == expected_page
        assert first[0]["id"] == expected_id
        assert all(anchor in first[0]["text"] for anchor in anchors)
        assert [chunk["id"] for chunk in first] == [chunk["id"] for chunk in second]
