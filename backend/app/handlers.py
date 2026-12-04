"""What the worker does for each job type.

    parse    extract chunks page by page (resumable), then queue an index job
    index    put one document's chunks into the search index, with vectors
             when an embedding model is configured
    reindex  rebuild the whole search index from SQLite
    unindex  drop a deleted document's rows from the search index
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from . import contextual, db, embeddings, index, jobs, parsers, podcasts, store
from .jobs import Job, JobFailed
from .llm import safe_error_message

logger = logging.getLogger(__name__)

SCANNED_PDF_HINT = "没有提取到可检索的文字。扫描版 PDF 请先用 tools/ocr 生成文字层后重新上传。"
EMPTY_EPUB_HINT = "EPUB 中没有可提取的文字章节。"
EMPTY_MD_HINT = "Markdown 文件中没有可提取的正文内容。"

# Parsing an intact file rarely succeeds on a second try; talking to an
# embedding provider or writing the index can.
MAX_ATTEMPTS = {"parse": 2, "index": 3, "reindex": 2, "unindex": 3, "contextualize": 1, "podcast": 1}


def enqueue_parse(doc_id: str, *, force: bool = False) -> str:
    return jobs.enqueue("parse", {"doc_id": doc_id, "force": force}, dedupe_key=f"parse:{doc_id}", max_attempts=MAX_ATTEMPTS["parse"])


def enqueue_index(doc_id: str) -> str:
    return jobs.enqueue("index", {"doc_id": doc_id}, dedupe_key=f"index:{doc_id}", max_attempts=MAX_ATTEMPTS["index"])


def enqueue_reindex() -> str:
    return jobs.enqueue("reindex", {}, dedupe_key="reindex:all", max_attempts=MAX_ATTEMPTS["reindex"])


def enqueue_unindex(doc_id: str) -> str:
    return jobs.enqueue("unindex", {"doc_id": doc_id}, dedupe_key=f"unindex:{doc_id}", max_attempts=MAX_ATTEMPTS["unindex"])


def enqueue_contextualize(doc_id: str) -> str:
    return jobs.enqueue(
        "contextualize",
        {"doc_id": doc_id},
        dedupe_key=f"contextualize:{doc_id}",
        max_attempts=MAX_ATTEMPTS["contextualize"],
    )


def enqueue_podcast(podcast_id: str) -> str:
    return jobs.enqueue(
        "podcast",
        {"podcast_id": podcast_id},
        dedupe_key=f"podcast:{podcast_id}",
        max_attempts=MAX_ATTEMPTS["podcast"],
    )


# --- parse ------------------------------------------------------------------


def handle_parse(job: Job, report) -> None:
    doc_id = str(job.payload.get("doc_id") or "")
    document = store.load_document_safe(doc_id)
    if document is None:
        raise JobFailed("资料已被移除。", retryable=False)

    store.update_document(doc_id, status="parsing", error=None)
    source = store.source_path(doc_id, document["format"])
    if not source.is_file():
        raise JobFailed("原始文件不存在，请重新上传。", retryable=False)

    try:
        adapter = parsers.pick(document["format"])
    except parsers.ParseError as exc:
        raise JobFailed(str(exc), retryable=False) from exc

    start_page = max(1, int(job.checkpoint.get("next_page", 1) or 1))
    # Anything at or after the resume point may be half-written: redo it.
    store.replace_chunks_from(doc_id, start_page)

    progress = _Progress(report)
    total_pages = 0
    for page in adapter.iter_pages(
        source,
        doc_id=doc_id,
        doc_name=document["name"],
        start_page=start_page,
        on_progress=progress.update,
    ):
        store.replace_page(doc_id, page.page, page.chunks)
        total_pages = max(total_pages, page.total_pages)
        report(state={"next_page": page.page + 1})

    store.refresh_counts(doc_id)
    try:
        total_pages = max(total_pages, adapter.page_count(source))
    except parsers.ParseError:
        total_pages = total_pages or 0
    if total_pages:
        store.update_document_pages(doc_id, total_pages)

    if store.load_document(doc_id)["chunk_count"] == 0:
        hint = (
            EMPTY_EPUB_HINT
            if document["format"] == "epub"
            else EMPTY_MD_HINT
            if document["format"] == "md"
            else SCANNED_PDF_HINT
        )
        raise JobFailed(hint, retryable=False)

    describe = parsers.describe(document["format"])
    if describe is not None:
        try:
            metadata = describe(source)
        except parsers.ParseError:
            metadata = {}
        if isinstance(metadata, dict) and metadata.get("toc"):
            store.save_toc(doc_id, metadata["toc"])

    report(progress=96)
    store.update_document(doc_id, status="indexing", parser=adapter.name, index_state="none")
    enqueue_index(doc_id)


class _Progress:
    """Throttles progress writes so a page does not cost a transaction each."""

    def __init__(self, report) -> None:
        self._report = report
        self._last_value = -1.0
        self._last_time = 0.0

    def update(self, fraction: float) -> None:
        fraction = min(1.0, max(0.0, fraction))
        now = time.monotonic()
        settled = fraction - self._last_value >= 0.02 and now - self._last_time >= 0.5
        if not settled and fraction < 1.0:
            return
        self._last_value = fraction
        self._last_time = now
        # Parsing is the first 90%; indexing is the rest.
        self._report(progress=2 + int(88 * fraction))


# --- index ------------------------------------------------------------------


def handle_index(job: Job, report) -> None:
    doc_id = str(job.payload.get("doc_id") or "")
    document = store.load_document_safe(doc_id)
    if document is None:
        raise JobFailed("资料已被移除。", retryable=False)
    if document["status"] not in {"indexing", "ready"}:
        return  # parsing failed; there is nothing to index

    chunks = store.load_chunks(doc_id)
    if not chunks:
        store.update_document(doc_id, status="ready", index_state="none")
        return

    config = embeddings.embedding_config()
    vectors: list[list[float]] | None = None
    if config is not None:
        try:
            vectors = asyncio.run(_embed_document(config, doc_id, chunks, report))
        except Exception as exc:
            # The key is the secret here; never let it reach the job log.
            raise JobFailed("向量化失败：" + safe_error_message(exc, config.api_key)) from exc

    try:
        index.current().replace_document(doc_id, chunks, vectors)
    except Exception as exc:
        raise JobFailed("写入检索索引失败：" + safe_error_message(exc, "")) from exc

    status = "ready" if document["status"] == "indexing" else document["status"]
    store.update_document(doc_id, index_state="vector" if vectors is not None else "fts", status=status)
    report(progress=100)

    # Contextual retrieval is optional and only runs when the worker has its
    # own model configuration. A failed run is not retried here: the user can
    # trigger it explicitly after fixing the cause.
    if (
        contextual.available()
        and contextual.auto_enabled()
        and store.load_document(doc_id).get("context_state") == "none"
    ):
        enqueue_contextualize(doc_id)


async def _embed_document(config, doc_id: str, chunks: list[dict[str, Any]], report) -> list[list[float]]:
    dimension = await embeddings.embedding_dimension(config)

    # A different embedding model invalidates every stored vector.
    embedded_elsewhere = [d["id"] for d in store.list_documents() if d["index_state"] == "vector" and d["id"] != doc_id]
    if index.adopt_embedding_model(config.signature, dimension):
        for other in embedded_elsewhere:
            enqueue_index(other)

    vectors: list[list[float]] = []
    texts = [index.index_text(chunk) for chunk in chunks]
    step = embeddings.BATCH_SIZE * 4
    for start in range(0, len(texts), step):
        vectors.extend(await embeddings.embed_texts(config, texts[start : start + step]))
        report(progress=92 + int(8 * min(1.0, (start + step) / max(1, len(texts)))))
    return vectors


# --- contextual retrieval ---------------------------------------------------


def handle_contextualize(job: Job, report) -> None:
    doc_id = str(job.payload.get("doc_id") or "")
    document = store.load_document_safe(doc_id)
    if document is None:
        raise JobFailed("资料已被移除。", retryable=False)
    if document["status"] != "ready":
        raise JobFailed("资料尚未解析完成，不能生成检索上下文。", retryable=False)

    settings = contextual.settings()
    if not settings.available or settings.config is None:
        raise JobFailed(settings.reason or "上下文检索没有配置模型。", retryable=False)
    config = settings.config

    chunks = store.load_chunks(doc_id)
    if not chunks:
        store.set_context_state(doc_id, "failed", model=config.model, error="资料没有可用的文字片段。")
        raise JobFailed("资料没有可用的文字片段。", retryable=False)
    limit = contextual.max_chunks()
    if len(chunks) > limit:
        raise JobFailed(
            f"资料包含 {len(chunks)} 个片段，超过上下文检索上限 {limit}；"
            "可在 backend/.env 调整 CONTEXTUAL_MAX_CHUNKS，或先拆分资料。",
            retryable=False,
        )

    store.set_context_state(doc_id, "generating", model=config.model)
    try:
        reused = _reuse_cached_contexts(doc_id, chunks)
        pending = [chunk for chunk in chunks if not chunk.get("context")]
        report(progress=2)
        if pending:
            positions = {str(chunk["id"]): position for position, chunk in enumerate(chunks)}
            doc_block = contextual.document_block(chunks)
            asyncio.run(
                _generate_contexts(
                    config=config,
                    document=document,
                    chunks=chunks,
                    pending=pending,
                    doc_block=doc_block,
                    positions=positions,
                    doc_id=doc_id,
                    report=report,
                )
            )
        store.set_context_state(doc_id, "ready", model=config.model)
    except Exception as exc:
        message = safe_error_message(exc, config.api_key)
        store.set_context_state(doc_id, "failed", model=config.model, error=message)
        if isinstance(exc, JobFailed):
            raise
        raise JobFailed("生成检索上下文失败：" + message, retryable=False) from exc

    if reused:
        logger.info("Reused %s cached contexts for %s", reused, doc_id)
    enqueue_index(doc_id)
    report(progress=100)


def _reuse_cached_contexts(doc_id: str, chunks: list[dict[str, Any]]) -> int:
    """Fill contexts for unchanged chunk text without another model call."""

    missing = [chunk for chunk in chunks if not chunk.get("context")]
    if not missing:
        return 0
    hashes = {str(chunk["id"]): contextual.text_hash(str(chunk.get("text") or "")) for chunk in missing}
    cached = store.load_context_cache(doc_id, list(hashes.values()))
    reused = 0
    for chunk in missing:
        hit = cached.get(hashes[str(chunk["id"])])
        if hit and str(hit.get("context") or "").strip():
            context = str(hit["context"])
            store.save_chunk_context(doc_id, str(chunk["id"]), context)
            chunk["context"] = context
            reused += 1
    return reused


async def _generate_contexts(
    *,
    config,
    document: dict[str, Any],
    chunks: list[dict[str, Any]],
    pending: list[dict[str, Any]],
    doc_block: str | None,
    positions: dict[str, int],
    doc_id: str,
    report,
) -> None:
    semaphore = asyncio.Semaphore(contextual.CONCURRENCY)
    total = len(pending)
    done = 0

    async def one(chunk: dict[str, Any]) -> None:
        nonlocal done
        position = positions.get(str(chunk["id"]), 0)
        source = doc_block if doc_block is not None else contextual.window_block(chunks, position)
        async with semaphore:
            raw, usage = await contextual.generate_one(
                config,
                source,
                str(document["name"]),
                chunk,
            )
        context = contextual.clean_context(raw) or contextual.metadata_context(str(document["name"]), chunk)
        text_hash = contextual.text_hash(str(chunk.get("text") or ""))
        store.save_chunk_context(doc_id, str(chunk["id"]), context)
        store.save_context_cache(doc_id, text_hash, context, config.model)
        store.record_llm_usage(
            purpose=contextual.PURPOSE,
            doc_id=doc_id,
            model=config.model,
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            cached_tokens=usage.get("cached_tokens", 0),
        )
        chunk["context"] = context
        done += 1
        report(progress=2 + int(96 * done / total))

    # Small batches bound the work lost when one call fails; finished chunks
    # are already in SQLite, so a retry skips them.
    for start in range(0, total, contextual.CONCURRENCY):
        await asyncio.gather(*(one(chunk) for chunk in pending[start : start + contextual.CONCURRENCY]))


# --- podcast ----------------------------------------------------------------


def handle_podcast(job: Job, report) -> None:
    podcast_id = str(job.payload.get("podcast_id") or "")
    try:
        podcasts.generate(podcast_id, report)
    except podcasts.PodcastNotFound as exc:
        raise JobFailed("这期播客已被移除。", retryable=False) from exc
    except podcasts.PodcastError as exc:
        raise JobFailed(str(exc), retryable=False) from exc
    except Exception as exc:
        logger.exception("Podcast %s crashed", podcast_id)
        raise JobFailed(f"播客生成失败：{exc.__class__.__name__}", retryable=False) from exc


# --- reindex / unindex ------------------------------------------------------


def handle_reindex(job: Job, report) -> None:
    """Rebuild the index from SQLite. Vectors are dropped, then re-embedded."""

    embedded_before = [d["id"] for d in store.list_documents() if d["index_state"] == "vector"]
    index.forget_embedding_model()
    total = index.current().rebuild()
    with db.transaction() as connection:
        connection.execute(
            "UPDATE documents SET index_state = 'fts' WHERE chunk_count > 0 AND status = 'ready'"
        )
    report(progress=70)
    logger.info("Rebuilt the search index from %s chunks", total)

    if embeddings.embedding_config() is not None:
        for doc_id in embedded_before:
            enqueue_index(doc_id)


def handle_unindex(job: Job, report) -> None:
    doc_id = str(job.payload.get("doc_id") or "")
    if store.is_valid_doc_id(doc_id):
        index.current().remove_document(doc_id)


HANDLERS = {
    "parse": handle_parse,
    "index": handle_index,
    "reindex": handle_reindex,
    "unindex": handle_unindex,
    "contextualize": handle_contextualize,
    "podcast": handle_podcast,
}


def run(job: Job, report) -> None:
    handler = HANDLERS.get(job.type)
    if handler is None:
        raise JobFailed(f"未知任务类型：{job.type}", retryable=False)
    handler(job, report)
