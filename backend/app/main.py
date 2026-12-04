"""FastAPI application for the Source-Linked Reader (the control plane).

This process only serves: it never parses documents, calls embedding models
to index, or writes the search index. Those are jobs, and jobs run in the
worker (see ``app.worker``).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import hmac
import json
import logging
import os
import signal
import tempfile
import threading
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlparse
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from . import (
    __version__,
    ankiconnect,
    annotations,
    boards,
    cards,
    contextual,
    db,
    embeddings,
    explain,
    export,
    handlers,
    index,
    jobs,
    obsidian,
    parsers,
    podcast,
    podcasts,
    rerank,
    store,
    tutor,
    zotero,
    zotero_sync,
)
from .llm import (
    SnipContext,
    base_url_is_valid,
    build_messages,
    build_repair_messages,
    complete,
    model_config_is_set,
    resolve_light_config,
    resolve_llm_config,
    resolve_vision_model,
    safe_error_message,
    stream_completion,
)
from .paths import PROJECT_DIR
from .retrieval import retrieve_top_chunks
from .schemas import (
    AnkiPushRequest,
    BoardCreateRequest,
    BoardSaveRequest,
    CardCreateRequest,
    CardReviewRequest,
    CardUpdateRequest,
    ChatRequest,
    DeckCreateRequest,
    DeckUpdateRequest,
    ExplainRequest,
    MarkdownCreateRequest,
    PodcastCreateRequest,
    TutorSessionRequest,
    ZoteroAutoImportRequest,
    ZoteroImportRequest,
)

FRONTEND_DIST = PROJECT_DIR / "frontend" / "dist"

MAX_UPLOAD_BYTES = 60 * 1024 * 1024
MAX_SNIP_IMAGE_BYTES = 8 * 1024 * 1024
MAX_DIAGRAM_SOURCE_CHARS = 20_000
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MEDIA_TYPES = {
    "pdf": "application/pdf",
    "epub": "application/epub+zip",
    "md": "text/markdown; charset=utf-8",
}
logger = logging.getLogger(__name__)

# The EPUB reader renders book content in a same-origin frame, so the sandbox
# attribute alone cannot stop scripted books. This policy is what does:
# no script other than the app's own bundle may run, and nothing may talk to
# or navigate to another origin.
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self' 'wasm-unsafe-eval'",
        "style-src 'self' 'unsafe-inline' blob:",
        "img-src 'self' data: blob:",
        "font-src 'self' data: blob:",
        "media-src 'self' blob:",
        "connect-src 'self'",
        "worker-src 'self' blob:",
        "frame-src 'self' blob:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ]
)

_HTML_SECURITY_HEADERS = {
    "Cache-Control": "no-cache",
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Frame-Options": "DENY",
}
_TRUSTED_ORIGIN_HOSTS = {"127.0.0.1", "localhost", "::1", "tauri.localhost"}


def _is_trusted_origin(origin: str) -> bool:
    parsed = urlparse(origin.strip())
    if parsed.scheme not in {"http", "https", "tauri"}:
        return False
    if parsed.username or parsed.password:
        return False
    return (parsed.hostname or "").lower() in _TRUSTED_ORIGIN_HOSTS


@asynccontextmanager
async def lifespan(_app: FastAPI):
    store.ensure_data_dirs()
    store.import_legacy_documents()
    _queue_missing_indexes()
    # Opt-in Zotero auto-import. It sleeps unless the user switched it on.
    auto_import = asyncio.create_task(zotero_sync.run())
    try:
        yield
    finally:
        auto_import.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await auto_import


app = FastAPI(
    title="ReCite",
    description="Source-linked reader with a persistent job queue and hybrid retrieval.",
    version=__version__,
    lifespan=lifespan,
)


@app.middleware("http")
async def _guard_local_api_origin(request: Request, call_next):
    # Block cross-site browser requests (including simple form/bodyless POSTs)
    # from remote origins while allowing same-origin loopback, dev Vite and Tauri.
    if request.url.path.startswith("/api/"):
        origin = request.headers.get("origin")
        if origin and not _is_trusted_origin(origin):
            return JSONResponse(status_code=403, content={"detail": "拒绝来自非本机源的 API 请求。"})
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


def _queue_missing_indexes() -> None:
    """Documents with chunks that no search index knows about yet."""

    search_index = index.current()
    for document in store.list_documents():
        if document["status"] != "ready" or document["chunk_count"] <= 0:
            continue
        if document["index_state"] == "none":
            handlers.enqueue_index(document["id"])
            continue
        try:
            indexed = search_index.has_document(document["id"])
        except Exception:
            indexed = False
        if not indexed:
            store.update_document(document["id"], index_state="none")
            handlers.enqueue_index(document["id"])


# --- status -----------------------------------------------------------------


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/internal/shutdown", include_in_schema=False, status_code=202)
async def internal_shutdown(request: Request) -> Response:
    """Ask this process to stop; only the desktop shell knows the token."""

    expected = os.getenv("READER_SHUTDOWN_TOKEN", "").strip()
    provided = request.headers.get("x-shutdown-token", "").strip()
    if not expected or not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=403, detail="停机令牌无效。")

    timer = threading.Timer(0.25, _terminate_self)
    timer.daemon = True
    timer.start()
    return Response(status_code=202)


def _terminate_self() -> None:
    try:
        os.kill(os.getpid(), signal.SIGTERM)
    except OSError:
        logger.warning("Could not request a graceful shutdown", exc_info=True)


@app.get("/api/status")
async def status() -> dict[str, Any]:
    embedding = embeddings.describe()
    try:
        pdf_parser = parsers.pdf_parser_name()
    except parsers.ParseError as exc:
        pdf_parser = f"error: {exc}"
    documents = store.list_documents()
    return {
        "worker_alive": jobs.worker_alive(),
        "pending_jobs": jobs.pending_count(),
        "embedding": {**embedding, "indexed_documents": sum(d["index_state"] == "vector" for d in documents)},
        "parser": {"pdf": pdf_parser, "docling": parsers.docling_pdf.available()},
        "contextual": contextual.settings().describe(),
        "rerank": rerank.describe(),
        "podcast": podcast.describe(),
    }


# --- documents --------------------------------------------------------------


@app.post("/api/documents", status_code=201)
async def create_document(
    file: UploadFile = File(...),
    kind: str = Form(store.DEFAULT_MATERIAL_KIND),
) -> dict[str, dict]:
    material_kind = kind.strip().lower()
    if material_kind not in store.MATERIAL_KINDS:
        raise HTTPException(status_code=400, detail="资料类型必须是 textbook 或 reference。")

    original_name = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not original_name:
        original_name = "document"
    if len(original_name) > 180:
        stem, dot, extension = original_name.rpartition(".")
        original_name = (stem[:170] + dot + extension) if dot and len(extension) <= 8 else original_name[:177]

    try:
        data = await file.read(MAX_UPLOAD_BYTES + 1)
    finally:
        await file.close()

    if not data:
        raise HTTPException(status_code=400, detail="上传的文件为空。")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件不能超过 60 MB。")
    try:
        fmt = store.detect_format(original_name, data)
    except store.DocumentFormatError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        meta = await run_in_threadpool(
            store.create_document,
            source_bytes=data,
            name=original_name,
            kind=material_kind,
            fmt=fmt,
        )
    except OSError as exc:
        logger.exception("Could not store the upload")
        raise HTTPException(status_code=500, detail="保存文件失败，请重试。") from exc

    handlers.enqueue_parse(meta["id"])
    return {"document": meta}


@app.post("/api/documents/markdown", status_code=201)
async def create_markdown_document(body: MarkdownCreateRequest) -> dict[str, dict]:
    """Create a Markdown library document directly (e.g. from an AI synthesis or pasted note)."""

    raw_title = body.title.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not raw_title:
        raise HTTPException(status_code=400, detail="标题不能为空。")
    if not raw_title.lower().endswith((".md", ".markdown")):
        raw_title = f"{raw_title}.md"
    if len(raw_title) > 180:
        raw_title = raw_title[:177] + ".md"

    content = body.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="Markdown 正文不能为空。")
    raw_bytes = (content + "\n").encode("utf-8")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="内容不能超过 60 MB。")

    linked_sources = [doc_id for doc_id in dict.fromkeys(body.source_doc_ids) if store.is_valid_doc_id(doc_id)]
    external_source: dict[str, Any] = {"provider": body.origin}
    if linked_sources:
        external_source["source_doc_ids"] = linked_sources

    try:
        meta = await run_in_threadpool(
            store.create_document,
            source_bytes=raw_bytes,
            name=raw_title,
            kind=body.kind,
            fmt="md",
            external_source=external_source,
        )
    except OSError as exc:
        logger.exception("Could not store markdown note")
        raise HTTPException(status_code=500, detail="保存 Markdown 资料失败，请重试。") from exc

    handlers.enqueue_parse(meta["id"])
    return {"document": meta}


@app.get("/api/documents")
async def get_documents() -> dict[str, list[dict]]:
    return {"documents": store.list_documents()}


@app.get("/api/documents/{doc_id}")
async def get_document(doc_id: str) -> dict[str, Any]:
    try:
        meta = store.load_document(doc_id)
        toc = store.load_toc(doc_id)
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc
    return {"document": meta, "toc": toc}


@app.get("/api/documents/{doc_id}/file")
async def get_document_file(doc_id: str) -> FileResponse:
    try:
        meta = store.load_document(doc_id)
        path = store.source_path(doc_id, meta["format"])
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc

    if not path.is_file():
        raise HTTPException(status_code=404, detail="文档文件不存在。")

    return FileResponse(
        path,
        media_type=MEDIA_TYPES.get(meta["format"], "application/octet-stream"),
        headers={
            "Cache-Control": "private, max-age=3600",
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(meta['name'])}",
        },
    )


@app.get("/api/documents/{doc_id}/markdown")
async def get_markdown_document(doc_id: str) -> dict[str, Any]:
    """Parsed section structure for interactive Markdown reading and anchored margin notes."""

    try:
        meta = store.load_document(doc_id)
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="资料不存在或已被移除。") from exc
    if meta["format"] != "md":
        raise HTTPException(status_code=400, detail="该资料不是 Markdown 格式。")
    source = store.source_path(doc_id, "md")
    if not source.is_file():
        raise HTTPException(status_code=404, detail="文档文件不存在。")
    try:
        raw, sections = await run_in_threadpool(
            parsers.markdown_doc.document_sections,
            source,
            fallback_title=Path(meta["name"]).stem or meta["name"],
        )
    except parsers.ParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    chunks = store.load_chunks(doc_id)
    first_chunk_by_section: dict[int, str] = {}
    for chunk in chunks:
        sec_no = int(chunk.get("page") or 0)
        if sec_no >= 1 and sec_no not in first_chunk_by_section:
            first_chunk_by_section[sec_no] = str(chunk["id"])
    for sec in sections:
        sec["first_chunk_id"] = first_chunk_by_section.get(int(sec["section"]))

    return {
        "document": meta,
        "raw": raw,
        "sections": sections,
    }


@app.post("/api/explain")
async def explain_passage(body: ExplainRequest, request: Request) -> dict[str, Any]:
    """Generate a layered, anchored AI margin note (hint / expand / verify)."""

    if not model_config_is_set(
        body_api_key=body.api_key,
        body_base_url=body.base_url,
        header_api_key=request.headers.get("x-api-key"),
        header_base_url=request.headers.get("x-base-url"),
    ):
        raise HTTPException(
            status_code=400,
            detail="未配置模型：请在 backend/.env 设置 OPENAI_API_KEY / OPENAI_BASE_URL，或在「API 设置」中填写。",
        )

    try:
        document = store.load_document(body.doc_id)
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="资料不存在或已被移除。") from exc

    config = resolve_llm_config(
        body_api_key=body.api_key,
        body_base_url=body.base_url,
        body_model=body.model,
        header_api_key=request.headers.get("x-api-key"),
        header_base_url=request.headers.get("x-base-url"),
        header_model=request.headers.get("x-model"),
    )
    if not base_url_is_valid(config.base_url):
        raise HTTPException(status_code=400, detail="Base URL 必须是完整的 http:// 或 https:// 地址。")

    try:
        return await explain.generate_margin_note(
            config=config,
            document=document,
            mode=body.mode,
            quote=body.quote,
            section_text=body.section_text,
            heading=body.heading,
            user_note=body.user_note,
            compare_doc_ids=body.compare_doc_ids,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="生成伴读解释失败：" + safe_error_message(exc, config.api_key),
        ) from exc


@app.get("/api/chunks/{chunk_id}")
async def get_chunk(chunk_id: str) -> dict[str, Any]:
    chunk = store.load_chunk(chunk_id)
    if chunk is None:
        raise HTTPException(status_code=404, detail="片段不存在。")
    return {"chunk": chunk}


@app.get("/api/search")
async def search_library_endpoint(
    q: str = Query(..., min_length=1, max_length=500),
    doc_ids: list[str] | None = Query(default=None),
    limit: int = Query(default=12, ge=1, le=20),
) -> dict[str, Any]:
    """Instant full-text/hybrid search across ready documents without calling a chat model."""

    query = q.strip()
    if not query:
        raise HTTPException(status_code=400, detail="搜索词不能为空。")

    requested: list[str] = []
    if doc_ids:
        for entry in doc_ids:
            for item in entry.split(","):
                cleaned = item.strip()
                if cleaned and cleaned not in requested:
                    requested.append(cleaned)

    ready_ids: list[str] = []
    if requested:
        for doc_id in requested:
            try:
                meta = store.load_document(doc_id)
            except store.DocumentNotFound as exc:
                raise HTTPException(status_code=404, detail="资料不存在或已被移除。") from exc
            if meta["status"] == "ready":
                ready_ids.append(doc_id)
    else:
        ready_ids = [doc["id"] for doc in store.list_documents(ready_only=True)]

    if not ready_ids:
        return {"query": query, "results": []}

    try:
        results = await retrieve_top_chunks(ready_ids, query, top_k=limit, require_match=True)
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="资料不存在或已被移除。") from exc
    return {"query": query, "results": results}


@app.delete("/api/documents/{doc_id}")
async def delete_document(doc_id: str) -> Response:
    try:
        store.load_document(doc_id)
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc
    try:
        await run_in_threadpool(store.delete_document, doc_id)
    except OSError as exc:
        raise HTTPException(status_code=500, detail="删除失败，请重试。") from exc
    handlers.enqueue_unindex(doc_id)
    return Response(status_code=204)


@app.post("/api/documents/{doc_id}/reparse", status_code=202)
async def reparse_document(doc_id: str) -> dict[str, Any]:
    try:
        meta = store.load_document(doc_id)
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc

    if meta["status"] in {"queued", "parsing", "indexing"}:
        raise HTTPException(status_code=409, detail="这份资料正在处理中。")
    store.update_document(doc_id, status="queued", error=None)
    handlers.enqueue_parse(doc_id, force=True)
    return {"document": store.load_document(doc_id)}


# --- contextual retrieval (Phase 3) -----------------------------------------


@app.post("/api/documents/{doc_id}/contextualize", status_code=202)
async def contextualize_document(doc_id: str) -> dict[str, Any]:
    try:
        document = store.load_document(doc_id)
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc
    if document["status"] != "ready":
        raise HTTPException(status_code=409, detail="资料尚未解析完成。")
    settings = contextual.settings()
    if not settings.available:
        raise HTTPException(status_code=409, detail=settings.reason or "上下文检索未配置。")
    if document["context_state"] in {"queued", "generating"}:
        return {"document": document, "queued": False}
    if document["context_state"] == "ready":
        return {"document": document, "queued": False}

    store.set_context_state(doc_id, "queued", model=settings.config.model if settings.config else None)
    handlers.enqueue_contextualize(doc_id)
    return {"document": store.load_document(doc_id), "queued": True}


@app.post("/api/contextual/run", status_code=202)
async def run_contextual_retrieval() -> dict[str, Any]:
    settings = contextual.settings()
    if not settings.available:
        raise HTTPException(status_code=409, detail=settings.reason or "上下文检索未配置。")

    queued: list[str] = []
    for document in store.list_documents():
        if document["status"] != "ready":
            continue
        if document["context_state"] not in {"none", "failed"}:
            continue
        store.set_context_state(
            document["id"],
            "queued",
            model=settings.config.model if settings.config else None,
        )
        handlers.enqueue_contextualize(document["id"])
        queued.append(document["id"])
    return {"queued": len(queued), "document_ids": queued}


@app.get("/api/contextual/stats")
async def contextual_stats() -> dict[str, Any]:
    settings = contextual.settings()
    return {
        **settings.describe(),
        **store.context_totals(),
        "usage": store.llm_usage_summary(contextual.PURPOSE),
        "rerank": rerank.describe(),
        "pending_jobs": jobs.pending_count(),
    }


# --- two-host podcasts (Phase 3) --------------------------------------------


@app.get("/api/podcasts")
async def list_podcasts() -> dict[str, Any]:
    return {"podcasts": podcasts.list_podcasts()}


@app.post("/api/podcasts", status_code=202)
async def create_podcast(body: PodcastCreateRequest) -> dict[str, Any]:
    description = podcast.describe()
    if not description["available"]:
        raise HTTPException(status_code=409, detail=str(description["reason"] or "播客生成未配置。"))

    doc_ids = list(dict.fromkeys(body.doc_ids))
    for doc_id in doc_ids:
        document = store.load_document_safe(doc_id)
        if document is None:
            raise HTTPException(status_code=404, detail="所选资料不存在。")
        if document["status"] != "ready":
            raise HTTPException(status_code=409, detail="所选资料尚未解析完成。")

    record = podcasts.create_podcast(doc_ids, title=body.title, focus=body.focus)
    handlers.enqueue_podcast(record["id"])
    return {"podcast": record}


@app.get("/api/podcasts/{podcast_id}")
async def load_podcast(podcast_id: str) -> dict[str, Any]:
    try:
        return {"podcast": podcasts.load_podcast(podcast_id)}
    except podcasts.PodcastNotFound as exc:
        raise HTTPException(status_code=404, detail="播客不存在。") from exc


@app.post("/api/podcasts/{podcast_id}/retry", status_code=202)
async def retry_podcast(podcast_id: str) -> dict[str, Any]:
    description = podcast.describe()
    if not description["available"]:
        raise HTTPException(status_code=409, detail=str(description["reason"] or "播客生成未配置。"))
    try:
        record = podcasts.retry_podcast(podcast_id)
    except podcasts.PodcastNotFound as exc:
        raise HTTPException(status_code=404, detail="播客不存在。") from exc
    except podcasts.PodcastError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    handlers.enqueue_podcast(podcast_id)
    return {"podcast": record}


@app.get("/api/podcasts/{podcast_id}/audio")
async def podcast_audio(podcast_id: str) -> FileResponse:
    try:
        path = podcasts.audio_file(podcast_id)
    except podcasts.PodcastNotFound as exc:
        raise HTTPException(status_code=404, detail="播客音频尚未生成。") from exc
    return FileResponse(path, media_type="audio/mpeg", filename="podcast.mp3")


@app.delete("/api/podcasts/{podcast_id}", status_code=204)
async def delete_podcast(podcast_id: str) -> Response:
    if not podcasts.delete_podcast(podcast_id):
        raise HTTPException(status_code=404, detail="播客不存在。")
    return Response(status_code=204)


# --- spatial whiteboards (Phase 3) ------------------------------------------


@app.get("/api/boards")
async def list_boards() -> dict[str, Any]:
    return {"boards": boards.list_boards()}


@app.post("/api/boards", status_code=201)
async def create_board(body: BoardCreateRequest) -> dict[str, Any]:
    return {"board": boards.create_board(body.title)}


@app.get("/api/boards/{board_id}")
async def load_board(board_id: str) -> dict[str, Any]:
    try:
        return {"board": boards.load_board(board_id)}
    except boards.BoardNotFound as exc:
        raise HTTPException(status_code=404, detail="白板不存在。") from exc


@app.put("/api/boards/{board_id}")
async def save_board(board_id: str, body: BoardSaveRequest) -> dict[str, Any]:
    try:
        board = boards.save_board(board_id, title=body.title, graph=body.graph)
    except boards.BoardNotFound as exc:
        raise HTTPException(status_code=404, detail="白板不存在。") from exc
    except boards.BoardError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"board": board}


@app.delete("/api/boards/{board_id}", status_code=204)
async def delete_board(board_id: str) -> Response:
    if not boards.delete_board(board_id):
        raise HTTPException(status_code=404, detail="白板不存在。")
    return Response(status_code=204)


# --- annotations (W3C Web Annotation Data Model) ----------------------------


@app.get("/api/documents/{doc_id}/annotations")
async def list_annotations(doc_id: str) -> dict[str, list[dict]]:
    try:
        return {"annotations": store.list_annotations(doc_id)}
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc


@app.post("/api/documents/{doc_id}/annotations", status_code=201)
async def create_annotation(doc_id: str, request: Request) -> dict[str, Any]:
    try:
        meta = store.load_document(doc_id)
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc

    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="标注必须是 JSON。") from exc

    annotation_id = uuid4().hex
    created = db.utcnow()
    try:
        annotation = annotations.normalize_annotation(
            payload,
            doc_id=doc_id,
            doc_format=meta["format"],
            annotation_id=annotation_id,
            now=created,
            page_count=int(meta["pages"]),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    store.save_annotation(doc_id, annotation, annotation_id=annotation_id, created_at=created)
    return {"annotation": annotation, "id": annotation_id}


@app.patch("/api/documents/{doc_id}/annotations/{annotation_id}")
async def update_annotation(doc_id: str, annotation_id: str, request: Request) -> dict[str, Any]:
    try:
        existing = store.load_annotation(doc_id, annotation_id)
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc
    if existing is None:
        raise HTTPException(status_code=404, detail="标注不存在。")

    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="标注更新必须是 JSON。") from exc

    now = db.utcnow()
    try:
        updated = annotations.update_annotation(existing, payload, now=now)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    store.update_annotation(doc_id, annotation_id, updated, updated_at=now)
    return {"annotation": updated, "id": annotation_id}


@app.delete("/api/documents/{doc_id}/annotations/{annotation_id}", status_code=204)
async def delete_annotation(doc_id: str, annotation_id: str) -> Response:
    try:
        store.load_document(doc_id)
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc
    if not store.delete_annotation(doc_id, annotation_id):
        raise HTTPException(status_code=404, detail="标注不存在。")
    return Response(status_code=204)


# --- tutor sessions, cards and review ---------------------------------------


@app.post("/api/tutor/sessions", status_code=201)
async def create_tutor_session(body: TutorSessionRequest) -> dict[str, Any]:
    ready_ids: list[str] = []
    for doc_id in dict.fromkeys(body.doc_ids):
        try:
            document = store.load_document(doc_id)
        except store.DocumentNotFound as exc:
            raise HTTPException(status_code=404, detail="资料不存在或已被移除。") from exc
        if document["status"] == "ready":
            ready_ids.append(doc_id)
    if not ready_ids:
        raise HTTPException(status_code=409, detail="所选资料还没有解析完成。")
    session = tutor.create_session(ready_ids, body.question)
    return {"session": tutor.payload(session)}


@app.get("/api/cards")
async def get_cards(status: str | None = None) -> dict[str, Any]:
    try:
        return {"cards": cards.list_cards(status)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/cards", status_code=201)
async def create_card(body: CardCreateRequest) -> dict[str, Any]:
    try:
        card = cards.create_card(
            front=body.front,
            back=body.back,
            source=body.source,
            status=body.status,
            deck_id=body.deck_id,
        )
    except cards.DeckNotFound as exc:
        raise HTTPException(status_code=404, detail="牌组不存在。") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"card": card}


@app.patch("/api/cards/{card_id}")
async def update_card(card_id: str, body: CardUpdateRequest) -> dict[str, Any]:
    try:
        card = cards.update_card(
            card_id,
            front=body.front,
            back=body.back,
            status=body.status,
            deck_id=body.deck_id,
        )
    except (cards.CardNotFound, cards.DeckNotFound) as exc:
        raise HTTPException(status_code=404, detail="卡片或牌组不存在。") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"card": card}


@app.delete("/api/cards/{card_id}", status_code=204)
async def remove_card(card_id: str) -> Response:
    try:
        cards.delete_card(card_id)
    except cards.CardNotFound as exc:
        raise HTTPException(status_code=404, detail="卡片不存在。") from exc
    except cards.CardStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Response(status_code=204)


@app.post("/api/cards/{card_id}/review")
async def review_card(card_id: str, body: CardReviewRequest) -> dict[str, Any]:
    try:
        card = cards.review_card(card_id, body.rating, duration_ms=body.duration_ms)
    except cards.CardNotFound as exc:
        raise HTTPException(status_code=404, detail="卡片不存在。") from exc
    except cards.CardStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"card": card}


@app.post("/api/cards/{card_id}/undo")
async def undo_card_review(card_id: str) -> dict[str, Any]:
    try:
        card = cards.undo_review(card_id)
    except cards.CardNotFound as exc:
        raise HTTPException(status_code=404, detail="卡片不存在。") from exc
    except cards.CardStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"card": card}


@app.get("/api/review/queue")
async def get_review_queue(deck_id: str | None = None, limit: int = 50) -> dict[str, Any]:
    return {"cards": cards.review_queue(deck_id=deck_id, limit=limit)}


@app.get("/api/review/summary")
async def get_review_summary() -> dict[str, Any]:
    return cards.summary()


@app.get("/api/review/stats")
async def get_review_stats(days: int = 30) -> dict[str, Any]:
    return cards.stats(days=days)


@app.get("/api/decks")
async def get_decks() -> dict[str, Any]:
    return {
        "decks": [
            {
                "id": deck.id,
                "name": deck.name,
                "exam_date": deck.exam_date,
                "desired_retention": deck.desired_retention,
            }
            for deck in cards.list_decks()
        ]
    }


@app.post("/api/decks", status_code=201)
async def create_deck(body: DeckCreateRequest) -> dict[str, Any]:
    try:
        deck = cards.create_deck(body.name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "deck": {
            "id": deck.id,
            "name": deck.name,
            "exam_date": deck.exam_date,
            "desired_retention": deck.desired_retention,
        }
    }


@app.delete("/api/decks/{deck_id}", status_code=204)
async def delete_deck(deck_id: str) -> Response:
    try:
        cards.delete_deck(deck_id)
    except cards.DeckNotFound as exc:
        raise HTTPException(status_code=404, detail="牌组不存在。") from exc
    except cards.CardStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Response(status_code=204)


@app.patch("/api/decks/{deck_id}")
async def patch_deck(deck_id: str, body: DeckUpdateRequest) -> dict[str, Any]:
    try:
        deck = cards.update_deck(
            deck_id,
            name=body.name,
            exam_date=body.exam_date,
            clear_exam_date=body.clear_exam_date,
            desired_retention=body.desired_retention,
        )
    except cards.DeckNotFound as exc:
        raise HTTPException(status_code=404, detail="牌组不存在。") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "deck": {
            "id": deck.id,
            "name": deck.name,
            "exam_date": deck.exam_date,
            "desired_retention": deck.desired_retention,
        }
    }


# --- Phase 4 local ecosystem bridges (Zotero / AnkiConnect) -----------------


@app.get("/api/integrations/status")
async def integrations_status() -> dict[str, Any]:
    """Read-only probe of optional local bridges; never blocks core features."""

    zotero_state, anki_state = await asyncio.gather(
        zotero.probe(),
        ankiconnect.probe(),
    )
    return {
        "zotero": zotero_state,
        "anki": anki_state,
        "obsidian": obsidian.describe(),
    }


@app.get("/api/integrations/obsidian")
async def obsidian_status() -> dict[str, Any]:
    """Whether the optional, isolated Obsidian export folder is configured."""

    return obsidian.describe()


@app.post("/api/documents/{doc_id}/export/obsidian")
async def export_document_to_obsidian(doc_id: str) -> dict[str, Any]:
    """Write this document's annotations and cards into OBSIDIAN_EXPORT_DIR only."""

    try:
        return await run_in_threadpool(obsidian.export_document, doc_id)
    except store.DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc
    except obsidian.ObsidianDisabled as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except obsidian.ObsidianConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError:
        logger.exception("Could not write the Obsidian export")
        raise HTTPException(status_code=500, detail="写入 Obsidian 导出目录失败，请检查权限。")


@app.get("/api/integrations/zotero/items")
async def list_zotero_items(
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=30, ge=1, le=100),
) -> dict[str, Any]:
    try:
        items = await zotero.list_attachments(query=q, limit=limit)
    except zotero.ZoteroUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except zotero.ZoteroError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    existing_by_key: dict[str, str] = {}
    for document in store.list_documents():
        ext = document.get("external_source")
        if isinstance(ext, dict) and ext.get("provider") == "zotero" and ext.get("attachment_key"):
            existing_by_key[str(ext["attachment_key"])] = str(document["id"])

    for item in items:
        item["already_imported_doc_id"] = existing_by_key.get(item["attachment_key"])

    return {"items": items}


@app.post("/api/integrations/zotero/import", status_code=201)
async def import_zotero_item(body: ZoteroImportRequest) -> JSONResponse:
    try:
        meta, already_imported = await zotero_sync.import_attachment(
            body.attachment_key,
            kind=body.kind,
        )
    except zotero.ZoteroUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except zotero.ZoteroError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError:
        logger.exception("Could not store imported Zotero attachment")
        raise HTTPException(status_code=500, detail="保存导入的资料失败，请重试。")

    return JSONResponse(
        status_code=200 if already_imported else 201,
        content={"document": meta, "already_imported": already_imported},
    )


@app.get("/api/integrations/zotero/auto-import")
async def zotero_auto_import_status() -> dict[str, Any]:
    """State of the opt-in auto-import of newly saved Zotero attachments."""

    return zotero_sync.status()


@app.put("/api/integrations/zotero/auto-import")
async def set_zotero_auto_import(body: ZoteroAutoImportRequest) -> dict[str, Any]:
    """Switch auto-import on (needs Zotero running for its baseline) or off."""

    if not body.enabled:
        return await zotero_sync.disable()
    try:
        return await zotero_sync.enable()
    except zotero.ZoteroUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except zotero.ZoteroError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/integrations/zotero/auto-import/check")
async def check_zotero_auto_import() -> dict[str, Any]:
    """Look for new attachments now instead of waiting for the next interval."""

    if not zotero_sync.is_enabled():
        raise HTTPException(status_code=409, detail="自动导入未开启。")
    imported = await zotero_sync.check_once(force_full=True)
    return {"imported": imported, "status": zotero_sync.status()}


@app.post("/api/integrations/anki/push")
async def push_cards_to_anki(body: AnkiPushRequest) -> dict[str, Any]:
    """Explicit user-triggered push of local cards to AnkiConnect (no background sync)."""

    if body.card_ids:
        selected: list[dict[str, Any]] = []
        for card_id in dict.fromkeys(body.card_ids):
            try:
                selected.append(cards.get_card(card_id))
            except cards.CardNotFound as exc:
                raise HTTPException(status_code=404, detail=f"卡片不存在：{card_id}") from exc
    else:
        status_filter = None if body.status == "all" else body.status
        selected = cards.list_cards(status_filter, deck_id=body.deck_id, limit=500)

    zotero_keys_by_doc: dict[str, str] = {}
    for document in store.list_documents():
        ext = document.get("external_source")
        if isinstance(ext, dict) and ext.get("provider") == "zotero" and ext.get("attachment_key"):
            zotero_keys_by_doc[str(document["id"])] = str(ext["attachment_key"])

    try:
        result = await ankiconnect.push_cards(
            selected,
            deck_name=body.deck_name,
            zotero_keys_by_doc=zotero_keys_by_doc,
        )
    except ankiconnect.AnkiConnectUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ankiconnect.AnkiConnectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return result


# --- chat -------------------------------------------------------------------


@app.post("/api/chat")
async def chat(body: ChatRequest, request: Request) -> StreamingResponse:
    requested_doc_ids = body.doc_ids or ([body.doc_id] if body.doc_id else [])
    doc_ids = list(
        dict.fromkeys(
            doc_id.strip()
            for doc_id in requested_doc_ids
            if doc_id and doc_id.strip()
        )
    )
    if not doc_ids:
        raise HTTPException(status_code=400, detail="请至少勾选一份资料。")

    all_documents: dict[str, dict] = {}
    for doc_id in doc_ids:
        try:
            all_documents[doc_id] = store.load_document(doc_id)
        except store.DocumentNotFound as exc:
            raise HTTPException(status_code=404, detail="资料不存在或已被移除。") from exc

    ready_ids = [doc_id for doc_id in doc_ids if all_documents[doc_id]["status"] == "ready"]
    if not ready_ids:
        busy = any(d["status"] in {"queued", "parsing", "indexing"} for d in all_documents.values())
        raise HTTPException(
            status_code=409,
            detail="所选资料还在解析中，请稍候再问。" if busy else "所选资料解析失败，请在资料库中查看原因。",
        )

    # A socratic answer can be a short "不知道" or "靠太阳". Retrieval must
    # follow the knowledge point (the session topic), not the bare answer,
    # otherwise the turn dies on an empty result set.
    tutor_session: tutor.TutorSession | None = None
    if body.mode == "socratic" and body.tutor_session_id:
        try:
            tutor_session = tutor.load_session(body.tutor_session_id)
        except tutor.SessionNotFound as exc:
            raise HTTPException(
                status_code=404, detail="导师会话不存在，请开始新的深学会话。"
            ) from exc

    retrieval_query = body.question
    if (
        tutor_session is not None
        and tutor_session.state != "complete"
        and tutor_session.topic
    ):
        retrieval_query = f"{tutor_session.topic} {body.question}"

    # Fail before retrieval: an unconfigured model would otherwise still run
    # search (and possibly an embedding request) only to fail later.
    if not model_config_is_set(
        body_api_key=body.api_key,
        body_base_url=body.base_url,
        header_api_key=request.headers.get("x-api-key"),
        header_base_url=request.headers.get("x-base-url"),
    ):
        raise HTTPException(
            status_code=400,
            detail="未配置模型：请在 backend/.env 设置 OPENAI_API_KEY / OPENAI_BASE_URL，或在「API 设置」中填写。",
        )

    try:
        sources = await retrieve_top_chunks(ready_ids, retrieval_query)
    except (store.DocumentNotFound, OSError) as exc:
        raise HTTPException(status_code=422, detail="资料索引缺失，请重新解析该资料。") from exc

    citations = {f"c{index}": chunk for index, chunk in enumerate(sources, start=1)}

    snip_context = _resolve_snip_context(body, all_documents)

    config = resolve_llm_config(
        body_api_key=body.api_key,
        body_base_url=body.base_url,
        body_model=body.model,
        header_api_key=request.headers.get("x-api-key"),
        header_base_url=request.headers.get("x-base-url"),
        header_model=request.headers.get("x-model"),
    )
    if not base_url_is_valid(config.base_url):
        raise HTTPException(
            status_code=400,
            detail="Base URL 必须是完整的 http:// 或 https:// 地址。",
        )

    if snip_context is not None and not any(
        (value or "").strip()
        for value in (
            body.api_key,
            body.base_url,
            request.headers.get("x-api-key"),
            request.headers.get("x-base-url"),
        )
    ):
        config = replace(
            config,
            model=resolve_vision_model(
                config,
                body_model=body.model,
                header_model=request.headers.get("x-model"),
            ),
        )

    messages = build_messages(body.question, list(citations.items()), snip_context)

    tutor_kind = ""
    phase_before = ""
    if body.mode == "socratic" and (sources or snip_context is not None):
        if tutor_session is None:
            tutor_session = tutor.create_session(ready_ids, body.question)
        tutor_session, tutor_kind, phase_before = tutor.begin_turn(
            tutor_session,
            question=body.question,
            force_reveal=body.force_reveal,
        )
        messages = tutor.build_tutor_messages(
            messages,
            tutor_session,
            tutor_kind,
            [turn.model_dump() for turn in body.history],
        )

    async def event_stream():
        yield _sse({"type": "citations", "data": citations})

        if not sources and snip_context is None:
            yield _sse({"type": "delta", "content": "当前资料没有可供检索的文字片段。"})
            yield _sse({"type": "done"})
            return

        nonlocal_tutor = tutor_session
        if nonlocal_tutor is not None and tutor_kind in {"probe", "reveal"}:
            yield _sse(
                {"type": "tutor", "data": tutor.payload(nonlocal_tutor)}
            )

        answer_stream = stream_completion(config, messages)
        answer_parts: list[str] = []
        control = tutor.ControlLine() if tutor_kind == "answer" else None
        decided = control is None
        verdict: str | None = None
        misconception: str | None = None
        stream_error: str | None = None

        try:
            async for text in answer_stream:
                if await request.is_disconnected():
                    return
                if control is not None and not decided:
                    visible = control.feed(text)
                    if control.done:
                        decided = True
                        verdict = control.verdict
                        misconception = control.misconception
                        nonlocal_tutor = tutor.apply_verdict(
                            nonlocal_tutor, phase_before, verdict, misconception
                        )
                        yield _sse(
                            {
                                "type": "tutor",
                                "data": tutor.payload(nonlocal_tutor, verdict),
                            }
                        )
                    if visible:
                        answer_parts.append(visible)
                        yield _sse({"type": "delta", "content": visible})
                else:
                    answer_parts.append(text)
                    yield _sse({"type": "delta", "content": text})
        except Exception as exc:
            logger.warning("LLM stream failed: %s", exc.__class__.__name__)
            stream_error = "模型调用失败：" + safe_error_message(exc, config.api_key)
        finally:
            await answer_stream.aclose()

        if control is not None and not decided:
            rest = control.flush()
            decided = True
            verdict = control.verdict
            misconception = control.misconception
            nonlocal_tutor = tutor.apply_verdict(
                nonlocal_tutor, phase_before, verdict, misconception
            )
            yield _sse(
                {"type": "tutor", "data": tutor.payload(nonlocal_tutor, verdict)}
            )
            if rest:
                answer_parts.append(rest)
                yield _sse({"type": "delta", "content": rest})

        if nonlocal_tutor is not None:
            answer = "".join(answer_parts).strip()
            try:
                nonlocal_tutor = tutor.finish_turn(nonlocal_tutor, answer)
                _maybe_save_tutor_card(
                    nonlocal_tutor,
                    tutor_kind,
                    verdict,
                    misconception,
                    answer,
                    sources,
                )
            except Exception:
                logger.exception("Could not finish tutor turn")

        if stream_error:
            yield _sse({"type": "error", "message": stream_error})

        yield _sse({"type": "done"})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _resolve_snip_context(
    body: ChatRequest,
    document_metas: dict[str, dict],
) -> SnipContext | None:
    raw_image = (body.image_base64 or "").strip()
    if not raw_image:
        return None

    if body.page is None:
        raise HTTPException(status_code=400, detail="框选图片缺少页码。")

    snip_doc_id = (body.snip_doc_id or body.doc_id or "").strip()
    if not snip_doc_id:
        raise HTTPException(status_code=400, detail="框选图片缺少来源资料。")

    meta = document_metas.get(snip_doc_id)
    if meta is None:
        try:
            meta = store.load_document(snip_doc_id)
        except store.DocumentNotFound as exc:
            raise HTTPException(status_code=404, detail="框选图片图片来源不存在。") from exc

    page_count = int(meta.get("pages", 0) or 0)
    if page_count and body.page > page_count:
        raise HTTPException(status_code=400, detail="框选图片页码超出资料范围。")

    image_base64 = _normalize_png_base64(raw_image)
    page_text = (body.page_text or "").strip()
    if not page_text:
        try:
            page_text = _page_text_from_chunks(snip_doc_id, body.page)
        except (store.DocumentNotFound, OSError):
            page_text = ""

    return SnipContext(
        image_base64=image_base64,
        page=body.page,
        page_text=page_text,
        doc_name=str(meta.get("name") or "未命名资料"),
    )


def _normalize_png_base64(value: str) -> str:
    encoded = value.strip()
    if encoded.startswith("data:"):
        header, _, payload = encoded.partition(",")
        if not header.lower().startswith("data:image/png") or not payload:
            raise HTTPException(status_code=400, detail="框选图片必须是 PNG。")
        encoded = payload

    encoded = "".join(encoded.split())
    try:
        decoded = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="框选图片 Base64 数据无效。") from exc

    if len(decoded) > MAX_SNIP_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="框选图片不能超过 8 MB。")
    if not decoded.startswith(PNG_SIGNATURE):
        raise HTTPException(status_code=400, detail="框选图片必须是 PNG。")

    return encoded


def _page_text_from_chunks(doc_id: str, page: int) -> str:
    chunks = store.load_chunks_page(doc_id, page)
    texts = [str(chunk.get("text", "")).strip() for chunk in chunks]
    return "\n".join(text for text in texts if text)[:12_000]


def _sse(payload: dict) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"data: {encoded}\n\n"


def _tutor_card_source(session: tutor.TutorSession, sources: list[dict[str, Any]]) -> dict[str, Any]:
    source: dict[str, Any] = {"session_id": session.id}
    if sources:
        chunk = sources[0]
        source.update(
            {
                "chunk_id": chunk.get("id"),
                "doc_id": chunk.get("doc_id"),
                "doc_name": chunk.get("doc_name"),
                "page": chunk.get("page"),
                "quote": str(chunk.get("text") or "")[:400],
            }
        )
    return source


def _maybe_save_tutor_card(
    session: tutor.TutorSession,
    kind: str,
    verdict: str | None,
    misconception: str | None,
    answer: str,
    sources: list[dict[str, Any]],
) -> None:
    """Turn a revealed explanation or a named misconception into an inbox card."""

    front = (session.probe or session.topic).strip()
    if not front:
        return
    source = _tutor_card_source(session, sources)
    if kind == "reveal":
        if not answer:
            return
        back = answer
    elif kind == "answer" and verdict == "wrong" and misconception:
        quote = str(source.get("quote") or "").strip()
        if quote:
            where = f"{source.get('doc_name') or '资料'} · 第 {source.get('page')} 页"
            back = f"待补充：{misconception}\n\n资料原文：{quote}（{where}）"
        else:
            back = f"待补充：{misconception}"
    else:
        return

    for existing in cards.list_cards("pending", limit=500):
        if (
            existing["source"].get("session_id") == session.id
            and existing["front"] == front
        ):
            # A wrong-answer draft already sits in the inbox; the revealed
            # explanation upgrades it instead of creating a duplicate.
            if kind == "reveal":
                cards.update_card(existing["id"], back=back)
            return
    cards.create_card(front=front, back=back, source=source, status="pending")


# --- diagram repair ---------------------------------------------------------


class DiagramRepairRequest(BaseModel):
    kind: Literal["mermaid", "markmap"]
    source: str = Field(min_length=1, max_length=MAX_DIAGRAM_SOURCE_CHARS)
    error: str = Field(default="", max_length=2_000)

    api_key: str | None = Field(default=None, max_length=8192)
    base_url: str | None = Field(default=None, max_length=2048)
    model: str | None = Field(default=None, max_length=256)
    light_model: str | None = Field(default=None, max_length=256)


@app.post("/api/diagrams/repair")
async def repair_diagram(body: DiagramRepairRequest, request: Request) -> dict[str, Any]:
    """One repair attempt by the cheap tier. The caller falls back to the source."""

    if not model_config_is_set(
        body_api_key=body.api_key,
        body_base_url=body.base_url,
        header_api_key=request.headers.get("x-api-key"),
        header_base_url=request.headers.get("x-base-url"),
    ):
        raise HTTPException(
            status_code=400,
            detail="未配置模型：请在 backend/.env 设置 OPENAI_API_KEY / OPENAI_BASE_URL，或在「API 设置」中填写。",
        )

    main_config = resolve_llm_config(
        body_api_key=body.api_key,
        body_base_url=body.base_url,
        body_model=body.model,
        header_api_key=request.headers.get("x-api-key"),
        header_base_url=request.headers.get("x-base-url"),
        header_model=request.headers.get("x-model"),
    )
    if not base_url_is_valid(main_config.base_url):
        raise HTTPException(status_code=400, detail="Base URL 必须是完整的 http:// 或 https:// 地址。")

    config = resolve_light_config(
        main_config,
        body_light_model=body.light_model,
        header_light_model=request.headers.get("x-light-model"),
    )
    messages = build_repair_messages(body.kind, body.source, body.error)
    try:
        repaired = await complete(config, messages, max_tokens=4_000)
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail="模型调用失败：" + safe_error_message(exc, config.api_key)
        ) from exc

    repaired = _strip_fences(repaired, body.kind)
    if not repaired or repaired.strip() == body.source.strip():
        return {"repaired": None}
    return {"repaired": repaired}


def _strip_fences(text: str, kind: str) -> str:
    text = text.strip()
    if "```" in text:
        inner = text.split("```")[1] if text.count("```") >= 2 else ""
        inner = inner.strip()
        if inner.lower().startswith(kind):
            inner = inner[len(kind):].strip()
        text = inner or text
    return text.strip()


# --- export ------------------------------------------------------------------


@app.get("/api/export/cards.md")
async def export_cards_markdown() -> Response:
    return Response(
        content=export.cards_markdown(),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{export.cards_filename()}"'
            ),
        },
    )


@app.get("/api/export/annotations.md")
async def export_annotations_markdown(request: Request) -> Response:
    """Every annotation as Markdown; its links use the address the reader was opened from."""

    text = await run_in_threadpool(
        export.annotations_markdown,
        str(request.base_url).rstrip("/"),
    )
    return Response(
        content=text,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{export.annotations_filename()}"'
            ),
        },
    )


@app.get("/api/export/library.json")
async def export_library_json() -> Response:
    """The whole learning library as one readable JSON document."""

    payload = await run_in_threadpool(export.library_json)
    return Response(
        content=payload,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{export.library_filename()}"'
            ),
        },
    )


@app.get("/api/export/cards.apkg")
async def export_cards_apkg(status: str = "active") -> FileResponse:
    handle = tempfile.NamedTemporaryFile(
        prefix="reader-anki-", suffix=".apkg", delete=False
    )
    handle.close()
    archive = Path(handle.name)
    try:
        export.write_cards_apkg(archive, status=status)
    except ValueError as exc:
        archive.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        archive.unlink(missing_ok=True)
        raise
    return FileResponse(
        archive,
        media_type="application/octet-stream",
        filename=export.anki_filename(),
        background=BackgroundTask(archive.unlink, missing_ok=True),
    )


@app.get("/api/export/backup.zip")
async def export_backup_archive() -> FileResponse:
    handle = tempfile.NamedTemporaryFile(
        prefix="reader-backup-", suffix=".zip", delete=False
    )
    handle.close()
    archive = Path(handle.name)
    try:
        export.write_backup_archive(archive)
    except Exception:
        archive.unlink(missing_ok=True)
        raise
    return FileResponse(
        archive,
        media_type="application/zip",
        filename=export.backup_filename(),
        background=BackgroundTask(archive.unlink, missing_ok=True),
    )


# --- static frontend --------------------------------------------------------

_ASSETS_DIR = FRONTEND_DIST / "assets"
if _ASSETS_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="frontend-assets")

_PDFJS_DIR = FRONTEND_DIST / "pdfjs"
if _PDFJS_DIR.is_dir():
    app.mount("/pdfjs", StaticFiles(directory=str(_PDFJS_DIR)), name="pdfjs-assets")


@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def serve_frontend(path: str):
    if path == "api" or path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Not found")

    index = FRONTEND_DIST / "index.html"
    if not index.is_file():
        return JSONResponse(
            {
                "message": "前端尚未构建。请运行 ./start.sh，或使用 ./dev.sh 启动开发服务器。",
            }
        )

    if path:
        requested = (FRONTEND_DIST / path).resolve()
        try:
            requested.relative_to(FRONTEND_DIST.resolve())
        except ValueError:
            raise HTTPException(status_code=404, detail="Not found") from None
        if requested.is_file() and requested != index.resolve():
            return FileResponse(requested)

    return FileResponse(index, headers=_HTML_SECURITY_HEADERS)
