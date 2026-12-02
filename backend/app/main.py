"""FastAPI application for the Source-Linked Reader."""

from __future__ import annotations

import base64
import binascii
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .ingest import PdfIngestError, extract_chunks
from .llm import (
    SnipContext,
    build_messages,
    resolve_llm_config,
    safe_error_message,
    stream_completion,
)
from .retrieval import retrieve_top_chunks
from .schemas import ChatRequest
from .store import (
    DEFAULT_MATERIAL_KIND,
    MATERIAL_KINDS,
    DocumentNotFound,
    ensure_data_dirs,
    list_documents,
    load_chunks,
    load_document,
    new_doc_id,
    pdf_path,
    save_document,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent
FRONTEND_DIST = PROJECT_DIR / "frontend" / "dist"

load_dotenv(BACKEND_DIR / ".env")

MAX_UPLOAD_BYTES = 60 * 1024 * 1024
MAX_SNIP_IMAGE_BYTES = 8 * 1024 * 1024
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_data_dirs()
    yield


app = FastAPI(
    title="Just a Simple Reader",
    description="Source-linked PDF reader with BM25 retrieval and citation streaming.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/documents")
async def get_documents() -> dict[str, list[dict]]:
    return {"documents": list_documents()}


@app.post("/api/documents", status_code=201)
async def create_document(
    file: UploadFile = File(...),
    kind: str = Form(DEFAULT_MATERIAL_KIND),
) -> dict[str, dict]:
    material_kind = kind.strip().lower()
    if material_kind not in MATERIAL_KINDS:
        raise HTTPException(status_code=400, detail="资料类型必须是 textbook 或 reference。")

    original_name = Path(file.filename or "document.pdf").name.strip()
    if not original_name:
        original_name = "document.pdf"
    if len(original_name) > 180:
        original_name = original_name[:177] + ".pdf"

    try:
        pdf_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    finally:
        await file.close()

    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="上传的文件为空。")
    if len(pdf_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="PDF 不能超过 60 MB。")
    if b"%PDF-" not in pdf_bytes[:1024]:
        raise HTTPException(status_code=400, detail="这不是有效的 PDF 文件。")

    doc_id = new_doc_id()
    try:
        chunks, page_count = await run_in_threadpool(
            extract_chunks,
            pdf_bytes,
            doc_id,
            original_name,
        )
    except PdfIngestError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    meta = {
        "id": doc_id,
        "name": original_name,
        "kind": material_kind,
        "pages": page_count,
        "chunk_count": len(chunks),
        "size": len(pdf_bytes),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }

    try:
        await run_in_threadpool(
            save_document,
            doc_id=doc_id,
            pdf_bytes=pdf_bytes,
            meta=meta,
            chunks=chunks,
        )
    except Exception as exc:
        logger.exception("Could not persist document %s", doc_id)
        raise HTTPException(status_code=500, detail="保存文档失败，请重试。") from exc

    return {"document": meta}


@app.get("/api/documents/{doc_id}")
async def get_document(doc_id: str) -> dict[str, dict]:
    try:
        meta = load_document(doc_id)
    except DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc
    return {"document": meta}


@app.get("/api/documents/{doc_id}/file")
async def get_document_file(doc_id: str) -> FileResponse:
    try:
        path = pdf_path(doc_id)
    except DocumentNotFound as exc:
        raise HTTPException(status_code=404, detail="文档不存在。") from exc

    if not path.is_file():
        raise HTTPException(status_code=404, detail="文档文件不存在。")

    return FileResponse(
        path,
        media_type="application/pdf",
        headers={"Cache-Control": "private, max-age=3600"},
    )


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

    document_metas: dict[str, dict] = {}
    for doc_id in doc_ids:
        try:
            document_metas[doc_id] = load_document(doc_id)
        except DocumentNotFound as exc:
            raise HTTPException(status_code=404, detail="资料不存在或已被移除。") from exc

    try:
        sources = retrieve_top_chunks(doc_ids, body.question)
    except (DocumentNotFound, OSError) as exc:
        raise HTTPException(status_code=422, detail="资料索引缺失，请重新上传该 PDF。") from exc

    citations = {
        f"c{index}": chunk
        for index, chunk in enumerate(sources, start=1)
    }

    snip_context = _resolve_snip_context(body, document_metas)

    config = resolve_llm_config(
        body_api_key=body.api_key,
        body_base_url=body.base_url,
        body_model=body.model,
        header_api_key=request.headers.get("x-api-key"),
        header_base_url=request.headers.get("x-base-url"),
        header_model=request.headers.get("x-model"),
    )

    parsed_base_url = urlparse(config.base_url)
    if parsed_base_url.scheme not in {"http", "https"} or not parsed_base_url.netloc:
        raise HTTPException(
            status_code=400,
            detail="Base URL 必须是完整的 http:// 或 https:// 地址。",
        )

    messages = build_messages(body.question, list(citations.items()), snip_context)

    async def event_stream():
        yield _sse({"type": "citations", "data": citations})

        if not sources and snip_context is None:
            yield _sse({"type": "delta", "content": "当前资料没有可供检索的文字片段。"})
            yield _sse({"type": "done"})
            return

        answer_stream = stream_completion(config, messages)
        try:
            async for text in answer_stream:
                if await request.is_disconnected():
                    return
                yield _sse({"type": "delta", "content": text})
        except Exception as exc:
            logger.warning("LLM stream failed: %s", exc.__class__.__name__)
            yield _sse(
                {
                    "type": "error",
                    "message": "模型调用失败：" + safe_error_message(exc, config.api_key),
                }
            )
        finally:
            await answer_stream.aclose()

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
            meta = load_document(snip_doc_id)
        except DocumentNotFound as exc:
            raise HTTPException(status_code=404, detail="框选图片来源资料不存在。") from exc

    page_count = int(meta.get("pages", 0) or 0)
    if page_count and body.page > page_count:
        raise HTTPException(status_code=400, detail="框选图片页码超出资料范围。")

    image_base64 = _normalize_png_base64(raw_image)
    page_text = (body.page_text or "").strip()
    if not page_text:
        try:
            page_text = _page_text_from_chunks(snip_doc_id, body.page)
        except (DocumentNotFound, OSError):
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
    chunks = load_chunks(doc_id)
    texts = [
        str(chunk.get("text", "")).strip()
        for chunk in chunks
        if int(chunk.get("page", 0) or 0) == page
    ]
    return "\n".join(text for text in texts if text)[:12_000]


def _sse(payload: dict) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"data: {encoded}\n\n"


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
        if requested.is_file():
            return FileResponse(requested)

    return FileResponse(index, headers={"Cache-Control": "no-cache"})
