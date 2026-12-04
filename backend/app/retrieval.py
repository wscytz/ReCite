"""Retrieval: the LanceDB index first, in-memory jieba + BM25 as the fallback.

Both channels return the same chunk shape and the same “top-k across the
selected documents” semantics, so the chat protocol does not care which one
answered.
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from threading import RLock
from typing import Any

import jieba
from rank_bm25 import BM25Okapi

from . import embeddings, index, rerank, store

jieba.setLogLevel(logging.ERROR)

TOP_K = 6
RERANK_CANDIDATES = 30
_CACHE_LIMIT = 6
_cache: OrderedDict[str, "_IndexEntry"] = OrderedDict()
_cache_lock = RLock()

logger = logging.getLogger(__name__)


# --- primary: search index ---------------------------------------------------


async def retrieve_top_chunks(
    doc_ids: str | Sequence[str],
    question: str,
    top_k: int = TOP_K,
    *,
    require_match: bool = False,
    local_only: bool = False,
) -> list[dict[str, Any]]:
    """Rank chunks across the selected documents for one question.

    ``local_only=True`` guarantees zero model or network calls (used by MCP):
    it skips query embeddings and external reranking while keeping local
    LanceDB ICU full-text search and the in-memory BM25 fallback.
    """

    normalized_ids = _normalize_doc_ids(doc_ids)
    if not normalized_ids:
        return []

    rerank_config = None if local_only else rerank.settings()
    # A reranker needs a wider net than the final answer: recall first, then
    # precision. Without one, ask the index for exactly what the prompt needs.
    candidate_k = min(RERANK_CANDIDATES, max(top_k * 5, top_k)) if rerank_config is not None else top_k

    documents = [store.load_document(doc_id) for doc_id in normalized_ids]
    found: list[dict[str, Any]] | None = None
    try:
        found = (
            await _from_index(documents, question, candidate_k, local_only=True)
            if local_only
            else await _from_index(documents, question, candidate_k)
        )
    except Exception as exc:  # the index is a cache; never let it break a question
        logger.warning("Search index unavailable, falling back to BM25: %s", exc.__class__.__name__)

    if found is None:
        found = retrieve_top_chunks_bm25(
            normalized_ids,
            question,
            candidate_k,
            require_match=require_match,
        )
    return await _maybe_rerank(question, found, top_k, rerank_config)


async def _maybe_rerank(
    question: str,
    found: list[dict[str, Any]],
    top_k: int,
    config: rerank.RerankConfig | None,
) -> list[dict[str, Any]]:
    if config is None or not found:
        return found[:top_k]

    try:
        order = await rerank.rerank(
            question,
            [index.index_text(chunk) for chunk in found],
            top_n=top_k,
            config=config,
        )
    except Exception as exc:
        # A reranker is an optimization, not a dependency.
        logger.warning("Reranker unavailable, using the recall order: %s", exc.__class__.__name__)
        return found[:top_k]

    if not order:
        return found[:top_k]

    selected = [found[position] for position in order if 0 <= position < len(found)]
    if len(selected) < top_k:
        selected_ids = {str(chunk["id"]) for chunk in selected}
        selected.extend(chunk for chunk in found if str(chunk["id"]) not in selected_ids)
    return selected[:top_k]


async def _from_index(
    documents: list[dict[str, Any]],
    question: str,
    top_k: int,
    *,
    local_only: bool = False,
) -> list[dict[str, Any]] | None:
    doc_ids = [document["id"] for document in documents]

    # Vectors only help when every selected document has them; a mix would
    # rank embedded documents unfairly against non-embedded ones.
    query_vector: list[float] | None = None
    if not local_only:
        config = embeddings.embedding_config()
        if config and documents and all(_is_embedded(document) for document in documents):
            query_vector = (await embeddings.embed_texts(config, [question]))[0]

    search_index = index.current()
    ranked_ids = await asyncio.to_thread(
        search_index.search,
        question,
        doc_ids,
        top_k=top_k,
        query_vector=query_vector,
    )
    if not ranked_ids:
        if any(document["index_state"] == "none" for document in documents):
            # Indexed nowhere yet (e.g. right after a legacy import).
            return None
        # A restored backup or interrupted index job can leave index_state set
        # while the LanceDB table has no rows for that document.
        if any(
            int(document.get("chunk_count") or 0) > 0
            and not await asyncio.to_thread(search_index.has_document, document["id"])
            for document in documents
        ):
            return None

    by_id = store.load_chunks_by_ids(ranked_ids)
    return [by_id[chunk_id] for chunk_id in ranked_ids if chunk_id in by_id]


def _is_embedded(document: dict[str, Any]) -> bool:
    return document["index_state"] == "vector" and int(document["chunk_count"]) > 0


def retrieve_top_chunks_sync(
    doc_ids: str | Sequence[str],
    question: str,
    top_k: int = TOP_K,
) -> list[dict[str, Any]]:
    """Blocking variant for scripts and tests."""

    return asyncio.run(retrieve_top_chunks(doc_ids, question, top_k))


# --- fallback: in-memory BM25 ------------------------------------------------


@dataclass(slots=True)
class _IndexEntry:
    signature: tuple[tuple[str, int], ...]
    chunks: list[dict[str, Any]]
    bm25: BM25Okapi | None


def tokenize(text: str) -> list[str]:
    """Tokenize Chinese and Latin text using jieba's mixed-language cut."""

    return [
        token
        for token in jieba.lcut(text.lower())
        if token.strip() and any(character.isalnum() for character in token)
    ]


def retrieve_top_chunks_bm25(
    doc_ids: str | Sequence[str],
    question: str,
    top_k: int = TOP_K,
    *,
    require_match: bool = False,
) -> list[dict[str, Any]]:
    """Search one combined BM25 corpus across every selected document."""

    normalized_ids = _normalize_doc_ids(doc_ids)
    if not normalized_ids:
        return []

    entry = _get_index(normalized_ids)
    if not entry.chunks or entry.bm25 is None:
        return []

    query_tokens = tokenize(question)
    if query_tokens:
        scores = entry.bm25.get_scores(query_tokens)
    else:
        if require_match:
            return []
        scores = [0.0] * len(entry.chunks)

    positions = list(range(len(entry.chunks)))
    if require_match:
        query_set = set(query_tokens)
        positions = [
            position
            for position in positions
            if float(scores[position]) > 0.0
            or bool(query_set.intersection(tokenize(index.index_text(entry.chunks[position]))))
        ]

    ranked = sorted(
        positions,
        key=lambda position: float(scores[position]),
        reverse=True,
    )
    return [entry.chunks[position] for position in ranked[: min(top_k, len(ranked))]]


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _normalize_doc_ids(doc_ids: str | Sequence[str]) -> tuple[str, ...]:
    if isinstance(doc_ids, str):
        values = [doc_ids]
    else:
        values = list(doc_ids)
    # Sorting makes cache keys and tie ordering deterministic regardless of the
    # order in which the user checked the documents.
    return tuple(sorted({value for value in values if value}))


def _get_index(doc_ids: tuple[str, ...]) -> _IndexEntry:
    cache_key = "|".join(doc_ids)
    # The revision bumps whenever a document's chunks are rewritten.
    signature = tuple((doc_id, store.document_revision(doc_id)) for doc_id in doc_ids)

    with _cache_lock:
        cached = _cache.get(cache_key)
        if cached is not None and cached.signature == signature:
            _cache.move_to_end(cache_key)
            return cached

    chunks: list[dict[str, Any]] = []
    for doc_id in doc_ids:
        chunks.extend(store.load_chunks(doc_id))

    corpus = [tokenize(index.index_text(chunk)) for chunk in chunks]
    bm25 = BM25Okapi(corpus) if corpus else None
    entry = _IndexEntry(signature=signature, chunks=chunks, bm25=bm25)

    with _cache_lock:
        existing = _cache.get(cache_key)
        if existing is not None and existing.signature == signature:
            _cache.move_to_end(cache_key)
            return existing

        _cache[cache_key] = entry
        _cache.move_to_end(cache_key)
        while len(_cache) > _CACHE_LIMIT:
            _cache.popitem(last=False)

    return entry
