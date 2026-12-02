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

from . import db, embeddings, index, jobs, parsers, store
from .jobs import Job, JobFailed
from .llm import safe_error_message

logger = logging.getLogger(__name__)

SCANNED_PDF_HINT = "没有提取到可检索的文字。扫描版 PDF 请先用 tools/ocr 生成文字层后重新上传。"
EMPTY_EPUB_HINT = "EPUB 中没有可提取的文字章节。"

# Parsing an intact file rarely succeeds on a second try; talking to an
# embedding provider or writing the index can.
MAX_ATTEMPTS = {"parse": 2, "index": 3, "reindex": 2, "unindex": 3}


def enqueue_parse(doc_id: str, *, force: bool = False) -> str:
    return jobs.enqueue("parse", {"doc_id": doc_id, "force": force}, dedupe_key=f"parse:{doc_id}", max_attempts=MAX_ATTEMPTS["parse"])


def enqueue_index(doc_id: str) -> str:
    return jobs.enqueue("index", {"doc_id": doc_id}, dedupe_key=f"index:{doc_id}", max_attempts=MAX_ATTEMPTS["index"])


def enqueue_reindex() -> str:
    return jobs.enqueue("reindex", {}, dedupe_key="reindex:all", max_attempts=MAX_ATTEMPTS["reindex"])


def enqueue_unindex(doc_id: str) -> str:
    return jobs.enqueue("unindex", {"doc_id": doc_id}, dedupe_key=f"unindex:{doc_id}", max_attempts=MAX_ATTEMPTS["unindex"])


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
        raise JobFailed(
            EMPTY_EPUB_HINT if document["format"] == "epub" else SCANNED_PDF_HINT, retryable=False
        )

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
}


def run(job: Job, report) -> None:
    handler = HANDLERS.get(job.type)
    if handler is None:
        raise JobFailed(f"未知任务类型：{job.type}", retryable=False)
    handler(job, report)
