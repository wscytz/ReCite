"""Contextual Retrieval and optional reranking (Phase 3)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import contextual, handlers, index, jobs, rerank, retrieval, store, worker
from app.jobs import Job, JobFailed
from app.llm import build_messages

DOC_ID = "cccccccccccc"
FIXTURE_PDF = Path(__file__).parent / "fixtures" / "reader-smoke.pdf"


def seed(texts: list[tuple[int, str]], *, doc_id: str = DOC_ID, heading: str | None = None) -> None:
    chunks: list[dict[str, Any]] = []
    seen: dict[int, int] = {}
    for page, text in texts:
        position = seen.get(page, 0)
        seen[page] = position + 1
        chunks.append(
            {
                "id": f"{doc_id}_p{page}_{position}",
                "page": page,
                "idx": position,
                "text": text,
                "bboxes": [],
                "heading": heading,
            }
        )
    store.save_document(
        doc_id=doc_id,
        source_bytes=b"%PDF-1.4 seed",
        meta={"name": "上下文资料.pdf", "pages": 3},
        chunks=chunks,
    )


def enable_contextual(monkeypatch: pytest.MonkeyPatch, *, model: str = "light-test") -> None:
    monkeypatch.setenv("CONTEXTUAL_RETRIEVAL", "1")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("OPENAI_LIGHT_MODEL", model)


def fake_generator(monkeypatch: pytest.MonkeyPatch, *, words: str = "量子纠缠") -> list[str]:
    calls: list[str] = []

    async def generate(config, source_text, document_name, chunk):
        calls.append(str(chunk["id"]))
        return (
            f"{words}：这一片段属于本章的核心论证，承接前文的方法定义。",
            {"prompt_tokens": 100, "completion_tokens": 10, "cached_tokens": 80},
        )

    monkeypatch.setattr(contextual, "generate_one", generate)
    return calls


def run_contextualize() -> None:
    job = Job(id="job-context", type="contextualize", payload={"doc_id": DOC_ID}, attempts=1, max_attempts=2)
    reports: list[int] = []

    def report(progress: int | None = None, state: dict[str, Any] | None = None) -> None:
        if progress is not None:
            reports.append(progress)

    handlers.handle_contextualize(job, report)
    assert reports and reports[-1] == 100


# --- settings and helpers ---------------------------------------------------


def test_settings_are_off_without_the_backend_switch() -> None:
    settings = contextual.settings()
    assert settings.enabled is False and settings.available is False
    assert settings.reason and "CONTEXTUAL_RETRIEVAL" in settings.reason


def test_settings_require_a_backend_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTEXTUAL_RETRIEVAL", "1")
    settings = contextual.settings()
    assert settings.enabled is True and settings.available is False
    assert settings.reason and "OPENAI_" in settings.reason

    enable_contextual(monkeypatch, model="light-x")
    settings = contextual.settings()
    assert settings.available is True and settings.config is not None
    assert settings.config.model == "light-x"


def test_clean_context_strips_prefix_and_clamps_length() -> None:
    assert contextual.clean_context('  "上下文：本章讨论梯度。"  ') == "本章讨论梯度。"
    assert contextual.clean_context("  ") == ""
    long_text = "概" * (contextual.MAX_CONTEXT_CHARS + 50)
    cleaned = contextual.clean_context(long_text)
    assert len(cleaned) <= contextual.MAX_CONTEXT_CHARS + 1
    assert cleaned.endswith("…")


def test_document_block_and_window_block(monkeypatch: pytest.MonkeyPatch) -> None:
    chunks = [
        {"page": 1, "text": "第一章的内容" * 4, "heading": "绪论"},
        {"page": 2, "text": "第二章的内容" * 4, "heading": "方法"},
        {"page": 3, "text": "第三章的内容" * 4, "heading": "结论"},
    ]
    block = contextual.document_block(chunks)
    assert block is not None
    assert "[第2页][方法] 第二章的内容" in block

    window = contextual.window_block(chunks, 1)
    assert "第二章的内容" in window
    assert "第一章的内容" in window and "第三章的内容" in window

    monkeypatch.setattr(contextual, "MAX_DOC_CHARS", 20)
    assert contextual.document_block(chunks) is None


def test_answer_prompt_never_contains_the_generated_context() -> None:
    chunk = {"text": "原文片段", "context": "这是生成的背景摘要", "page": 2, "doc_name": "资料"}
    rendered = json.dumps(build_messages("问题", [("c1", chunk)]), ensure_ascii=False)
    assert "原文片段" in rendered
    assert "这是生成的背景摘要" not in rendered


# --- the worker job ---------------------------------------------------------


def test_contextualize_generates_contexts_records_usage_and_indexes(monkeypatch: pytest.MonkeyPatch) -> None:
    seed([(1, "梯度下降的定义。"), (2, "反向传播的计算。")])
    enable_contextual(monkeypatch)
    calls = fake_generator(monkeypatch)

    run_contextualize()

    document = store.load_document(DOC_ID)
    assert document["context_state"] == "ready" and document["context_model"] == "light-test"
    chunks = store.load_chunks(DOC_ID)
    assert len(calls) == len(chunks) == 2
    assert all("量子纠缠" in str(chunk.get("context")) for chunk in chunks)

    usage = store.llm_usage_summary("contextual")
    assert usage["requests"] == 2
    assert usage["prompt_tokens"] == 200 and usage["cached_tokens"] == 160
    assert usage["cache_read_ratio"] == 0.8

    # The handler enqueues a fresh index pass; the worker drains it.
    worker.main(["--drain"])
    assert store.load_document(DOC_ID)["index_state"] == "fts"
    hits = index.current().search("量子纠缠", [DOC_ID], top_k=5)
    assert hits
    # The generated context is useful for retrieval but stays out of the
    # answer prompt (covered above), so both properties hold at once.
    assert all("量子纠缠" in str(store.load_chunks_by_ids([hit])[hit].get("context")) for hit in hits)


def test_contextualize_reuses_the_text_hash_cache_after_reparse(monkeypatch: pytest.MonkeyPatch) -> None:
    texts = [(1, "梯度下降的定义。"), (2, "反向传播的计算。")]
    seed(texts)
    enable_contextual(monkeypatch)
    calls = fake_generator(monkeypatch)
    run_contextualize()
    worker.main(["--drain"])
    assert len(calls) == 2

    # Rewrite page 1 with identical text: the chunk ids and text hash match,
    # so the cached context is reused and no model call is needed.
    store.replace_page(
        DOC_ID,
        1,
        [{"id": f"{DOC_ID}_p1_0", "page": 1, "idx": 0, "text": "梯度下降的定义。", "bboxes": []}],
    )
    store.refresh_counts(DOC_ID)
    assert store.load_document(DOC_ID)["context_state"] == "none"

    async def should_not_be_called(*args, **kwargs):
        raise AssertionError("the context cache should have been reused")

    monkeypatch.setattr(contextual, "generate_one", should_not_be_called)
    run_contextualize()
    assert store.load_document(DOC_ID)["context_state"] == "ready"
    page_one = store.load_chunks_page(DOC_ID, 1)[0]
    assert "量子纠缠" in str(page_one.get("context"))


def test_a_failed_generation_is_recorded_on_the_document(monkeypatch: pytest.MonkeyPatch) -> None:
    seed([(1, "梯度下降的定义。")])
    enable_contextual(monkeypatch)

    async def boom(*args, **kwargs):
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(contextual, "generate_one", boom)

    with pytest.raises(JobFailed):
        run_contextualize()

    document = store.load_document(DOC_ID)
    assert document["context_state"] == "failed"
    assert "provider exploded" in str(document["context_error"])


def test_contextualize_without_configuration_fails_with_a_readable_reason() -> None:
    seed([(1, "梯度下降的定义。")])
    job = Job(id="job-context", type="contextualize", payload={"doc_id": DOC_ID}, attempts=1, max_attempts=2)
    with pytest.raises(JobFailed) as error:
        handlers.handle_contextualize(job, lambda **_: None)
    assert "CONTEXTUAL_RETRIEVAL" in str(error.value)


# --- retrieval and reranking ------------------------------------------------


def test_retrieval_finds_a_word_that_only_exists_in_the_context(monkeypatch: pytest.MonkeyPatch) -> None:
    seed([(1, "上述方法在非凸场景下不再收敛。")])
    store.save_chunk_context(DOC_ID, f"{DOC_ID}_p1_0", "本节讨论正则化方法在非凸优化中的适用边界。")
    store.refresh_counts(DOC_ID)
    chunks = store.load_chunks(DOC_ID)
    index.current().replace_document(DOC_ID, chunks)
    store.update_document(DOC_ID, index_state="fts")

    results = asyncio.run(retrieval.retrieve_top_chunks([DOC_ID], "正则化 边界"))
    assert results and results[0]["id"] == f"{DOC_ID}_p1_0"

    # The in-memory BM25 fallback indexes the same contextual text.
    retrieval.clear_cache()
    assert retrieval.retrieve_top_chunks_bm25([DOC_ID], "正则化 边界")[0]["id"] == f"{DOC_ID}_p1_0"


def test_reranker_reorders_and_fills_missing_results(monkeypatch: pytest.MonkeyPatch) -> None:
    found = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    calls: list[list[str]] = []

    async def fake_rerank(query, documents, *, top_n, config=None):
        calls.append(documents)
        return [2, 0]  # drops "b" entirely; we must fill it from the tail

    monkeypatch.setattr(rerank, "rerank", fake_rerank)
    config = rerank.RerankConfig(base_url="http://rerank.test/v1", api_key="", model="r")
    ordered = asyncio.run(retrieval._maybe_rerank("问题", found, 3, config))
    assert [chunk["id"] for chunk in ordered] == ["c", "a", "b"]
    assert calls and len(calls[0]) == 3


def test_reranker_failure_keeps_the_recall_order(monkeypatch: pytest.MonkeyPatch) -> None:
    found = [{"id": "a"}, {"id": "b"}]

    async def broken(*args, **kwargs):
        raise RuntimeError("timeout")

    monkeypatch.setattr(rerank, "rerank", broken)
    config = rerank.RerankConfig(base_url="http://rerank.test/v1", api_key="", model="r")
    ordered = asyncio.run(retrieval._maybe_rerank("问题", found, 2, config))
    assert [chunk["id"] for chunk in ordered] == ["a", "b"]


def test_retrieval_requests_a_wider_candidate_set_when_reranking(monkeypatch: pytest.MonkeyPatch) -> None:
    seed([(1, "梯度下降。")])
    captured: list[int] = []

    async def fake_index(documents, question, top_k):
        captured.append(top_k)
        return []

    monkeypatch.setattr(retrieval, "_from_index", fake_index)
    monkeypatch.setattr(
        rerank,
        "settings",
        lambda: rerank.RerankConfig(base_url="http://rerank.test/v1", api_key="", model="r"),
    )
    asyncio.run(retrieval.retrieve_top_chunks([DOC_ID], "梯度"))
    assert captured == [retrieval.RERANK_CANDIDATES]


# --- API --------------------------------------------------------------------


@pytest.fixture()
def client() -> TestClient:
    with TestClient(main_module.app) as test_client:
        yield test_client


def test_contextual_stats_and_run_endpoints(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seed([(1, "梯度下降的定义。")])
    stats = client.get("/api/contextual/stats").json()
    assert stats["enabled"] is False and stats["documents"]["total"] == 1
    assert stats["documents"]["none"] == 1

    assert client.post("/api/contextual/run").status_code == 409
    assert client.post(f"/api/documents/{DOC_ID}/contextualize").status_code == 409

    enable_contextual(monkeypatch)
    fake_generator(monkeypatch)
    response = client.post("/api/contextual/run")
    assert response.status_code == 202 and response.json()["queued"] == 1
    assert client.post(f"/api/documents/{DOC_ID}/contextualize").json()["queued"] is False

    worker.main(["--drain"])
    stats = client.get("/api/contextual/stats").json()
    assert stats["documents"]["ready"] == 1
    assert stats["chunks"]["with_context"] == 1
    assert stats["usage"]["requests"] == 1
    assert stats["usage"]["cache_read_ratio"] == 0.8
    assert stats["rerank"]["available"] is False

    status = client.get("/api/status").json()
    assert status["contextual"]["available"] is True
    assert status["rerank"]["available"] is False
    assert jobs.pending_count() == 0


def test_contextual_auto_can_be_disabled_without_disabling_manual_generation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PDF_PARSER", "pymupdf")
    enable_contextual(monkeypatch)
    monkeypatch.setenv("CONTEXTUAL_AUTO", "0")
    calls = fake_generator(monkeypatch)

    uploaded = client.post(
        "/api/documents",
        files={"file": ("reader-smoke.pdf", FIXTURE_PDF.read_bytes(), "application/pdf")},
        data={"kind": "textbook"},
    )
    doc_id = uploaded.json()["document"]["id"]
    worker.main(["--drain"])

    document = next(d for d in client.get("/api/documents").json()["documents"] if d["id"] == doc_id)
    assert document["status"] == "ready" and document["context_state"] == "none"
    assert calls == []

    assert client.post(f"/api/documents/{doc_id}/contextualize").json()["queued"] is True
    worker.main(["--drain"])
    document = next(d for d in client.get("/api/documents").json()["documents"] if d["id"] == doc_id)
    assert document["context_state"] == "ready"
    assert calls


def test_contextualize_endpoint_upload_flow(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PDF_PARSER", "pymupdf")
    enable_contextual(monkeypatch)
    calls = fake_generator(monkeypatch)

    uploaded = client.post(
        "/api/documents",
        files={"file": ("reader-smoke.pdf", FIXTURE_PDF.read_bytes(), "application/pdf")},
        data={"kind": "textbook"},
    )
    assert uploaded.status_code == 201
    doc_id = uploaded.json()["document"]["id"]
    worker.main(["--drain"])

    document = next(d for d in client.get("/api/documents").json()["documents"] if d["id"] == doc_id)
    assert document["status"] == "ready" and document["context_state"] == "ready"
    assert calls
    stats = client.get("/api/contextual/stats").json()
    assert stats["chunks"]["with_context"] == stats["chunks"]["total"] > 0
    assert stats["usage"]["requests"] == len(calls)
