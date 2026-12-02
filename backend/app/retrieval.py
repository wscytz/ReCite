"""In-memory BM25 index, cached per selected-document set."""

from __future__ import annotations

import logging
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from threading import RLock
from typing import Any

import jieba
from rank_bm25 import BM25Okapi

from .store import chunks_path, load_chunks

jieba.setLogLevel(logging.ERROR)

TOP_K = 6
_CACHE_LIMIT = 6
_cache: OrderedDict[str, "_IndexEntry"] = OrderedDict()
_cache_lock = RLock()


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


def retrieve_top_chunks(
    doc_ids: str | Sequence[str],
    question: str,
    top_k: int = TOP_K,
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
        scores = [0.0] * len(entry.chunks)

    ranked = sorted(
        range(len(entry.chunks)),
        key=lambda index: float(scores[index]),
        reverse=True,
    )
    return [entry.chunks[index] for index in ranked[: min(top_k, len(entry.chunks))]]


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
    signature = tuple(
        (doc_id, chunks_path(doc_id).stat().st_mtime_ns)
        for doc_id in doc_ids
    )

    with _cache_lock:
        cached = _cache.get(cache_key)
        if cached is not None and cached.signature == signature:
            _cache.move_to_end(cache_key)
            return cached

    chunks: list[dict[str, Any]] = []
    for doc_id in doc_ids:
        chunks.extend(load_chunks(doc_id))

    corpus = [tokenize(str(chunk.get("text", ""))) for chunk in chunks]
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
