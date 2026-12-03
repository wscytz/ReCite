"""Search index and retrieval: Chinese terms, scoping, hybrid, BM25 fallback."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from typing import Any

import pytest

from app import db, embeddings, index, retrieval, store

DOC_A = "aaaaaaaaaaaa"
DOC_B = "bbbbbbbbbbbb"

TEXTS_A = [
    (1, "周末我去图书馆自习，准备期末考试。"),
    (1, "神经网络训练中常见的梯度消失与梯度爆炸问题。"),
    (2, "内存泄漏会导致程序运行时间越长占用越高，最终崩溃。"),
    (3, "The quick brown fox jumps over the lazy dog."),
    (3, "中英混排：使用 Python 写 script 很方便。"),
]
TEXTS_B = [
    (1, "这个周末天气不错，适合出去走走。"),
    (2, "Transformer 使用 self-attention 机制，Training 时需要 GPU 内存。"),
]


def seed(doc_id: str, texts: list[tuple[int, str]], *, index_rows: bool = True, **meta: Any) -> dict[str, Any]:
    heading = meta.pop("heading", None)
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
                "bboxes": [[0.1, 0.1, 0.9, 0.2]],
                "heading": heading,
            }
        )
    document = store.save_document(
        doc_id=doc_id,
        source_bytes=b"%PDF-1.4 seed",
        meta={"name": f"{doc_id}.pdf", "pages": 3, **meta},
        chunks=chunks,
    )
    if index_rows:
        index.current().replace_document(doc_id, store.load_chunks(doc_id))
        store.update_document(doc_id, index_state="fts")
    return document


def ids(results: list[dict[str, Any]]) -> list[str]:
    return [chunk["id"] for chunk in results]


def test_chinese_two_character_terms_hit_with_icu() -> None:
    seed(DOC_A, TEXTS_A)
    for term, expected in [("周末", f"{DOC_A}_p1_0"), ("梯度", f"{DOC_A}_p1_1"), ("内存", f"{DOC_A}_p2_0")]:
        hits = index.current().search(term, [DOC_A], top_k=5)
        assert hits and hits[0] == expected, f"{term} should rank {expected} first, got {hits}"


def test_scope_is_limited_to_the_selected_documents() -> None:
    seed(DOC_A, TEXTS_A)
    seed(DOC_B, TEXTS_B)
    assert all(hit.startswith(DOC_A) for hit in index.current().search("周末", [DOC_A], top_k=6))
    both = index.current().search("周末", [DOC_A, DOC_B], top_k=6)
    assert {hit.split("_")[0] for hit in both} == {DOC_A, DOC_B}
    assert index.current().search("周末", ["cccccccccccc"], top_k=6) == []
    assert index.current().search("周末", ["../bad"], top_k=6) == []


def test_query_syntax_characters_never_break_search() -> None:
    seed(DOC_A, TEXTS_A)
    for query in ['什么是"梯度下降"？', '"周末 天气"', "梯度 AND 消失", "(梯度) OR (内存)", "C++ 模板", "D:\\dir\\file", "a+b*c", "???", ""]:
        assert isinstance(index.current().search(query, [DOC_A], top_k=6), list)


def test_replace_document_is_idempotent() -> None:
    seed(DOC_A, TEXTS_A)
    chunks = store.load_chunks(DOC_A)
    for _ in range(3):
        index.current().replace_document(DOC_A, chunks)
    table = index.current().table()
    assert table.count_rows() == len(TEXTS_A)


def test_rows_written_by_another_process_are_visible_immediately() -> None:
    seed(DOC_A, TEXTS_A)
    code = (
        "from app import index, store;"
        f"chunks=[{{'id':'{DOC_B}_p1_0','page':1,'idx':0,'text':'周末要复习梯度下降的推导。','bboxes':[]}}];"
        f"store.save_document(doc_id='{DOC_B}', source_bytes=b'%PDF-1.4 x', meta={{'name':'b.pdf','pages':1}}, chunks=chunks);"
        f"index.current().replace_document('{DOC_B}', chunks)"
    )
    subprocess.run([sys.executable, "-c", code], check=True, cwd=store.paths.BACKEND_DIR)
    assert index.current().search("推导", [DOC_B], top_k=5) == [f"{DOC_B}_p1_0"]


def test_search_before_any_index_raises_unavailable() -> None:
    store.ensure_data_dirs()
    with pytest.raises(index.IndexUnavailable):
        index.current().search("梯度", [DOC_A], top_k=5)


def test_embedding_config_needs_a_real_key_for_the_default_cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_MODEL", "embed-test")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert embeddings.embedding_config() is None

    monkeypatch.setenv("OPENAI_API_KEY", "local")
    assert embeddings.embedding_config() is None

    # A local gateway without a key is still usable.
    monkeypatch.setenv("EMBEDDING_BASE_URL", "http://127.0.0.1:9/v1")
    config = embeddings.embedding_config()
    assert config is not None and config.model == "embed-test"


def test_hybrid_search_uses_vectors_when_given() -> None:
    seed(DOC_A, TEXTS_A)
    chunks = store.load_chunks(DOC_A)
    vectors = [[float(i), 1.0, 0.0, 0.0] for i in range(len(chunks))]
    # Production order: the embedding model's dimension is adopted first.
    index.adopt_embedding_model("test|vectors", 4)
    index.current().replace_document(DOC_A, chunks, vectors)
    store.update_document(DOC_A, index_state="vector")
    assert index.current().vector_dim() == 4
    # A vector query with no matching words still returns rows (vector arm only).
    hits = index.current().search("zzz-no-such-word", [DOC_A], top_k=3, query_vector=[0.0, 1.0, 0.0, 0.0])
    assert hits and all(hit.startswith(DOC_A) for hit in hits)


def test_adopting_a_new_embedding_model_rebuilds_and_demotes_documents() -> None:
    seed(DOC_A, TEXTS_A)
    chunks = store.load_chunks(DOC_A)
    index.adopt_embedding_model("provider|model-zero", 3)
    index.current().replace_document(DOC_A, chunks, [[0.1] * 3 for _ in chunks])
    store.update_document(DOC_A, index_state="vector")
    assert index.adopt_embedding_model("provider|model-a", 3) is True
    assert index.embedding_signature() == "provider|model-a" and index.index_dim() == 3
    assert store.load_document(DOC_A)["index_state"] == "fts"
    index.current().replace_document(DOC_A, chunks, [[0.1] * 3 for _ in chunks])
    store.update_document(DOC_A, index_state="vector")
    assert index.adopt_embedding_model("provider|model-a", 3) is False
    assert store.load_document(DOC_A)["index_state"] == "vector"
    assert index.adopt_embedding_model("provider|model-b", 5) is True
    assert index.current().vector_dim() == 5


def test_rebuild_from_sqlite_restores_full_text_search() -> None:
    seed(DOC_A, TEXTS_A, index_rows=False)
    store.ensure_data_dirs()
    index.current().rebuild()
    assert index.current().search("梯度", [DOC_A], top_k=5) == [f"{DOC_A}_p1_1"]


def test_retrieval_prefers_the_index_and_returns_chunk_shape() -> None:
    seed(DOC_A, TEXTS_A)
    results = asyncio.run(retrieval.retrieve_top_chunks([DOC_A], "梯度消失"))
    assert results and results[0]["id"] == f"{DOC_A}_p1_1"
    chunk = results[0]
    assert {"id", "doc_id", "doc_name", "page", "text", "bboxes"} <= set(chunk)


def test_retrieval_falls_back_to_bm25_when_index_is_missing() -> None:
    seed(DOC_A, TEXTS_A, index_rows=False)
    results = asyncio.run(retrieval.retrieve_top_chunks([DOC_A], "梯度消失"))
    assert results and results[0]["id"] == f"{DOC_A}_p1_1"


def test_bm25_tokenizer_handles_mixed_language() -> None:
    tokens = retrieval.tokenize("使用 Python 写 script，梯度下降")
    assert "python" in tokens and "script" in tokens and "梯度" in tokens


def test_retrieval_ignores_non_ready_documents() -> None:
    store.create_document(source_bytes=b"%PDF-1.4", name="pending.pdf", fmt="pdf")  # queued
    results = asyncio.run(retrieval.retrieve_top_chunks([store.list_documents()[0]["id"]], "任何问题"))
    # No chunks, no index rows: an empty result, not an exception.
    assert results == []


def test_retrieval_cache_invalidates_on_new_chunks() -> None:
    seed(DOC_A, TEXTS_A, index_rows=False)
    assert retrieval.retrieve_top_chunks_bm25([DOC_A], "梯度")[0]["id"] == f"{DOC_A}_p1_1"
    store.replace_page(DOC_A, 1, [
        {"id": f"{DOC_A}_p1_0", "page": 1, "idx": 0, "text": "梯度 全新内容", "bboxes": []},
    ])
    store.refresh_counts(DOC_A)
    hits = retrieval.retrieve_top_chunks_bm25([DOC_A], "梯度")
    assert hits[0]["text"] == "梯度 全新内容"


def test_bm25_require_match_handles_empty_misses_and_single_chunk() -> None:
    seed(DOC_A, [(1, "欧姆定律定义：电压与电流成正比。")], index_rows=False)
    assert retrieval.retrieve_top_chunks_bm25([DOC_A], "欧姆定律", require_match=True)
    assert retrieval.retrieve_top_chunks_bm25([DOC_A], "完全不存在的词xyz", require_match=True) == []
    assert retrieval.retrieve_top_chunks_bm25([DOC_A], "   ", require_match=True) == []


def test_index_text_repairs_cjk_line_splits_and_strips_formula_boilerplate() -> None:
    chunk = {
        "heading": "1.3 欧姆 定律",
        "text": (
            "这就是欧姆 定律，用来判定胜\n负与电 动势；"
            "keep English spacing intact。\n"
            "（此处为公式，未转写为文本；可用「框选提问」查看）"
        ),
    }
    indexed = index.index_text(chunk)
    assert "欧姆定律" in indexed
    assert "胜负" in indexed
    assert "电动势" in indexed
    assert "keep English spacing intact" in indexed
    assert "此处为公式" not in indexed

    # Split Chinese words become searchable in LanceDB ICU FTS.
    seed(DOC_A, [(1, "向量一键判胜\n负"), (2, "普通段落内容")])
    assert index.current().search("胜负", [DOC_A], top_k=5) == [f"{DOC_A}_p1_0"]


