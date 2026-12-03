"""Offline retrieval evaluation harness tests."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

from app import index, store
from app.parsers import pymupdf_pdf

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "eval_retrieval.py"
FIXTURE_PDF = Path(__file__).parent / "fixtures" / "reader-smoke.pdf"


def _load_eval_module():
    spec = importlib.util.spec_from_file_location("eval_retrieval", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_eval_retrieval_runs_on_smoke_fixture(tmp_path: Path) -> None:
    module = _load_eval_module()
    pages = list(pymupdf_pdf.iter_pages(FIXTURE_PDF, doc_id="abcdef012345", doc_name="reader-smoke.pdf"))
    chunks = [chunk for page in pages for chunk in page.chunks]
    store.save_document(
        doc_id="abcdef012345",
        source_bytes=FIXTURE_PDF.read_bytes(),
        meta={"name": "reader-smoke.pdf", "pages": len(pages)},
        chunks=chunks,
    )
    index.current().replace_document("abcdef012345", store.load_chunks("abcdef012345"))
    store.update_document("abcdef012345", index_state="fts")

    cases_file = tmp_path / "cases.jsonl"
    cases_file.write_text(
        "\n".join(
            json.dumps(item, ensure_ascii=False)
            for item in [
                {"id": "c1", "question": "候鸟迁徙", "doc_match": "reader-smoke", "expected": {"page": 5}},
                {"id": "c2", "question": "tide pool", "doc_match": "reader-smoke", "expected": {"page": 6}},
                {"id": "c3", "question": "missing doc", "doc_match": "nonexistent", "expected": {"page": 1}},
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    loaded = module.load_cases(cases_file)
    assert len(loaded) == 3

    fts_report = asyncio.run(module.evaluate_cases(loaded, mode="fts", top_k=6))
    assert fts_report["evaluated"] == 2
    assert fts_report["skipped"] == 1
    assert fts_report["hit_at_1"] == 2
    assert fts_report["mrr"] == 1.0

    bm25_report = asyncio.run(module.evaluate_cases(loaded, mode="bm25", top_k=6))
    assert bm25_report["evaluated"] == 2
    assert bm25_report["hit_at_k"] == 2
