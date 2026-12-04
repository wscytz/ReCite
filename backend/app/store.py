"""Document store: original files on disk, everything else in SQLite.

``backend/data/docs/<doc_id>/source.pdf|source.epub`` holds the upload.
Metadata, chunks, annotations and jobs live in ``backend/data/app.db``.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from . import annotations, db, paths
from .parsers import chunking

logger = logging.getLogger(__name__)

MATERIAL_KINDS = frozenset({"textbook", "reference"})
DEFAULT_MATERIAL_KIND = "textbook"
FORMATS = ("pdf", "epub", "md")
SOURCE_FILENAMES = {"pdf": "source.pdf", "epub": "source.epub", "md": "source.md"}

STATUSES = ("queued", "parsing", "indexing", "ready", "failed")
INDEX_STATES = ("none", "fts", "vector")

# Layout written before the SQLite store existed. Imported once at startup,
# never rewritten in place.
META_FILENAME = "meta.json"
CHUNKS_FILENAME = "chunks.json"
PDF_FILENAME = "source.pdf"

_META_FIELDS = (
    "id",
    "name",
    "kind",
    "format",
    "pages",
    "chunk_count",
    "size",
    "created_at",
    "status",
    "error",
    "parser",
    "index_state",
    "context_state",
    "context_model",
    "context_error",
    "context_updated_at",
)

_DOC_ID_RE = re.compile(r"^[a-f0-9]{12}$")
_QUERY_BATCH = 400


class DocumentNotFound(Exception):
    """Raised when a document id does not exist in the store."""


class DocumentFormatError(ValueError):
    """Raised when an upload is neither a text PDF nor an EPUB."""


# --- paths -----------------------------------------------------------------


def ensure_data_dirs() -> None:
    db.initialize()
    paths.DOCS_DIR.mkdir(parents=True, exist_ok=True)
    paths.LANCEDB_DIR.mkdir(parents=True, exist_ok=True)


def is_valid_doc_id(doc_id: str) -> bool:
    return bool(_DOC_ID_RE.fullmatch(doc_id))


def doc_path(doc_id: str) -> Path:
    if not is_valid_doc_id(doc_id):
        raise DocumentNotFound(doc_id)
    return paths.DOCS_DIR / doc_id


def source_path(doc_id: str, fmt: str = "pdf") -> Path:
    return doc_path(doc_id) / SOURCE_FILENAMES[fmt]


def pdf_path(doc_id: str) -> Path:
    """The source file of a PDF document (kept for PDF-only callers)."""

    return source_path(doc_id, "pdf")


def new_doc_id() -> str:
    while True:
        doc_id = uuid4().hex[:12]
        if doc_path(doc_id).exists():
            continue
        with db.connect() as connection:
            if connection.execute("SELECT 1 FROM documents WHERE id = ?", (doc_id,)).fetchone() is None:
                return doc_id


def detect_format(filename: str, data: bytes) -> str:
    head = data[:1024]
    if b"%PDF-" in head:
        return "pdf"
    if head.startswith(b"PK\x03\x04") and _looks_like_epub(data):
        return "epub"
    lower = filename.strip().lower()
    if lower.endswith((".md", ".markdown")) and b"\x00" not in data:
        try:
            data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise DocumentFormatError("Markdown 文件必须是 UTF-8 编码。") from exc
        return "md"
    raise DocumentFormatError("仅支持带文字层的 PDF、EPUB 或 Markdown（.md）文件。")


def _looks_like_epub(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            if "META-INF/container.xml" not in names:
                return False
            if "mimetype" in names:
                return archive.read("mimetype").strip() == b"application/epub+zip"
    except (OSError, zipfile.BadZipFile, KeyError, ValueError):
        return False
    return True


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- write -----------------------------------------------------------------


def create_document(
    *,
    source_bytes: bytes,
    name: str,
    kind: str = DEFAULT_MATERIAL_KIND,
    fmt: str = "pdf",
    status: str = "queued",
    parser: str | None = None,
    index_state: str = "none",
    doc_id: str | None = None,
    created_at: str | None = None,
    adopt_existing: bool = False,
    external_source: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Store the uploaded file and insert its row; chunks come later.

    ``adopt_existing`` registers a directory that already holds the source
    file (a legacy ``meta.json`` layout) instead of writing a new one.
    """

    kind = _normalize_kind(kind)
    if fmt not in FORMATS:
        raise DocumentFormatError("不支持的文件格式。")

    ensure_data_dirs()
    doc_id = doc_id or new_doc_id()
    if not is_valid_doc_id(doc_id):
        raise DocumentNotFound(doc_id)
    destination = doc_path(doc_id)
    if destination.exists() and not (adopt_existing and source_path(doc_id, fmt).is_file()):
        raise FileExistsError(doc_id)

    temporary = paths.DOCS_DIR / f".{doc_id}.{uuid4().hex}.tmp"
    created_at = created_at or _public_timestamp()
    external_json = (
        json.dumps(external_source, ensure_ascii=False, separators=(",", ":"))
        if external_source
        else "{}"
    )

    created_dir = False
    try:
        if not destination.exists():
            temporary.mkdir()
            (temporary / SOURCE_FILENAMES[fmt]).write_bytes(source_bytes)
            os.replace(temporary, destination)
            created_dir = True
        with db.transaction() as connection:
            connection.execute(
                "INSERT INTO documents (id, name, kind, format, pages, chunk_count, size, created_at,"
                " content_hash, status, error, parser, index_state, revision, external_source_json)"
                " VALUES (?, ?, ?, ?, 0, 0, ?, ?, ?, ?, NULL, ?, ?, 1, ?)",
                (
                    doc_id,
                    name,
                    kind,
                    fmt,
                    len(source_bytes),
                    created_at,
                    content_hash(source_bytes),
                    status,
                    parser,
                    index_state,
                    external_json,
                ),
            )
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        if created_dir:
            shutil.rmtree(destination, ignore_errors=True)
        raise

    return load_document(doc_id)


def save_document(
    *,
    doc_id: str,
    source_bytes: bytes,
    meta: dict[str, Any],
    chunks: list[dict[str, Any]],
    adopt_existing: bool = False,
) -> dict[str, Any]:
    """Write a complete, ready document in one go (legacy import, tests)."""

    fmt = str(meta.get("format") or "pdf")
    if fmt not in FORMATS:
        fmt = "pdf"

    create_document(
        doc_id=doc_id,
        source_bytes=source_bytes,
        name=str(meta.get("name") or "document"),
        kind=str(meta.get("kind") or DEFAULT_MATERIAL_KIND),
        fmt=fmt,
        status="ready",
        parser=meta.get("parser"),
        created_at=str(meta.get("created_at")) if meta.get("created_at") else None,
        adopt_existing=adopt_existing,
    )
    try:
        with db.transaction() as connection:
            _delete_chunks(connection, doc_id)
            _insert_chunks(connection, doc_id, chunks)
        pages, _count = refresh_counts(doc_id)
        # Pages that carry no text (blank, pure images) still count as pages.
        declared_pages = int(meta.get("pages") or 0)
        if declared_pages > pages:
            update_document_pages(doc_id, declared_pages)
    except BaseException:
        if not adopt_existing:
            delete_document(doc_id)
        raise
    return load_document(doc_id)


def update_document(doc_id: str, **fields: Any) -> None:
    columns = {
        key: value
        for key, value in fields.items()
        if key
        in (
            "name",
            "kind",
            "format",
            "status",
            "error",
            "parser",
            "index_state",
            "context_state",
            "context_model",
            "context_error",
            "context_updated_at",
        )
    }
    if not columns:
        return
    assignments = ", ".join(f"{column} = ?" for column in columns)
    with db.transaction() as connection:
        connection.execute(f"UPDATE documents SET {assignments} WHERE id = ?", (*columns.values(), doc_id))


def update_document_pages(doc_id: str, pages: int) -> None:
    with db.transaction() as connection:
        connection.execute("UPDATE documents SET pages = ? WHERE id = ?", (pages, doc_id))


def save_toc(doc_id: str, toc: list[dict[str, Any]]) -> None:
    with db.transaction() as connection:
        connection.execute(
            "UPDATE documents SET toc_json = ? WHERE id = ?",
            (json.dumps(toc[:2000], ensure_ascii=False, separators=(",", ":")), doc_id),
        )


def load_toc(doc_id: str) -> list[dict[str, Any]]:
    with db.connect() as connection:
        row = connection.execute("SELECT toc_json FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if row is None:
        raise DocumentNotFound(doc_id)
    try:
        toc = json.loads(row["toc_json"])
    except ValueError:
        return []
    return toc if isinstance(toc, list) else []


def refresh_counts(doc_id: str) -> tuple[int, int]:
    """Recompute page/chunk totals and bump the revision (caches key on it)."""

    with db.transaction() as connection:
        row = connection.execute(
            "SELECT COALESCE(MAX(page), 0) AS pages, COUNT(*) AS chunks FROM chunks WHERE doc_id = ?",
            (doc_id,),
        ).fetchone()
        connection.execute(
            "UPDATE documents SET pages = ?, chunk_count = ?, revision = revision + 1 WHERE id = ?",
            (int(row["pages"]), int(row["chunks"]), doc_id),
        )
    return int(row["pages"]), int(row["chunks"])


def replace_chunks_from(doc_id: str, start_page: int) -> None:
    """Drop every chunk at or after ``start_page`` before (re)writing them."""

    with db.transaction() as connection:
        connection.execute("DELETE FROM chunks WHERE doc_id = ? AND page >= ?", (doc_id, max(1, start_page)))
        _mark_context_stale_in(connection, doc_id)


def replace_page(doc_id: str, page: int, chunks: list[dict[str, Any]]) -> None:
    """Idempotently store one page's chunks (ids are deterministic per page)."""

    with db.transaction() as connection:
        connection.execute("DELETE FROM chunks WHERE doc_id = ? AND page = ?", (doc_id, page))
        _insert_chunks(connection, doc_id, chunks)
        _mark_context_stale_in(connection, doc_id)


def _mark_context_stale_in(connection: Any, doc_id: str) -> None:
    connection.execute(
        "UPDATE documents SET context_state = 'none', context_error = NULL,"
        " context_updated_at = ? WHERE id = ? AND context_state != 'none'",
        (db.utcnow(), doc_id),
    )


def delete_document(doc_id: str) -> None:
    if not is_valid_doc_id(doc_id):
        raise DocumentNotFound(doc_id)
    with db.transaction() as connection:
        connection.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    shutil.rmtree(doc_path(doc_id), ignore_errors=True)


# --- read ------------------------------------------------------------------


def list_documents_in(connection: Any, ready_only: bool = False) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM documents" + (" WHERE status = 'ready'" if ready_only else "") + " ORDER BY created_at DESC, id"
    ).fetchall()
    return [_meta_from_row(row) for row in rows]


def load_tocs_in(connection: Any) -> dict[str, list[dict[str, Any]]]:
    rows = connection.execute("SELECT id, toc_json FROM documents").fetchall()
    result: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        try:
            toc = json.loads(row["toc_json"])
        except ValueError:
            toc = []
        result[str(row["id"])] = toc if isinstance(toc, list) else []
    return result


def list_documents(ready_only: bool = False) -> list[dict[str, Any]]:
    ensure_data_dirs()
    with db.connect() as connection:
        return list_documents_in(connection, ready_only=ready_only)


def load_document(doc_id: str) -> dict[str, Any]:
    if not is_valid_doc_id(doc_id):
        raise DocumentNotFound(doc_id)
    with db.connect() as connection:
        row = connection.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if row is None:
        raise DocumentNotFound(doc_id)
    return _meta_from_row(row)


def load_chunks(doc_id: str) -> list[dict[str, Any]]:
    if not is_valid_doc_id(doc_id):
        raise DocumentNotFound(doc_id)
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT c.*, d.name AS doc_name FROM chunks c JOIN documents d ON d.id = c.doc_id"
            " WHERE c.doc_id = ? ORDER BY c.page, c.idx",
            (doc_id,),
        ).fetchall()
    if not rows and load_document_safe(doc_id) is None:
        raise DocumentNotFound(doc_id)
    return [_chunk_from_row(row) for row in rows]


def load_chunks_page(doc_id: str, page: int) -> list[dict[str, Any]]:
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT c.*, d.name AS doc_name FROM chunks c JOIN documents d ON d.id = c.doc_id"
            " WHERE c.doc_id = ? AND c.page = ? ORDER BY c.idx",
            (doc_id, page),
        ).fetchall()
    return [_chunk_from_row(row) for row in rows]


def load_chunks_by_ids(chunk_ids: list[str]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    ids = list(dict.fromkeys(chunk_ids))
    with db.connect() as connection:
        for start in range(0, len(ids), _QUERY_BATCH):
            batch = ids[start : start + _QUERY_BATCH]
            placeholders = ", ".join("?" for _ in batch)
            rows = connection.execute(
                "SELECT c.*, d.name AS doc_name FROM chunks c JOIN documents d ON d.id = c.doc_id"
                f" WHERE c.id IN ({placeholders})",
                batch,
            ).fetchall()
            for row in rows:
                found[str(row["id"])] = _chunk_from_row(row)
    return found


def load_chunk(chunk_id: str) -> dict[str, Any] | None:
    """One chunk with its stored W3C selectors, for external readers."""

    with db.connect() as connection:
        row = connection.execute(
            "SELECT c.*, d.name AS doc_name FROM chunks c JOIN documents d ON d.id = c.doc_id"
            " WHERE c.id = ?",
            (chunk_id,),
        ).fetchone()
    if row is None:
        return None
    chunk = _chunk_from_row(row)
    chunk["selectors"] = json.loads(row["selectors_json"] or "[]")
    return chunk


def document_revision(doc_id: str) -> int:
    """Bumped whenever a document's chunks are rewritten; caches key on it."""

    with db.connect() as connection:
        row = connection.execute("SELECT revision FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if row is None:
        raise DocumentNotFound(doc_id)
    return int(row["revision"])


# --- contextual retrieval --------------------------------------------------

CONTEXT_STATES = ("none", "queued", "generating", "ready", "failed")


def set_context_state(
    doc_id: str,
    state: str,
    *,
    model: str | None = None,
    error: str | None = None,
) -> None:
    if state not in CONTEXT_STATES:
        raise ValueError(f"invalid context state: {state!r}")
    with db.transaction() as connection:
        connection.execute(
            "UPDATE documents SET context_state = ?, context_model = ?, context_error = ?,"
            " context_updated_at = ? WHERE id = ?",
            (state, model, error, db.utcnow(), doc_id),
        )


def save_chunk_context(doc_id: str, chunk_id: str, context: str) -> bool:
    with db.transaction() as connection:
        cursor = connection.execute(
            "UPDATE chunks SET context = ? WHERE doc_id = ? AND id = ?",
            (context, doc_id, chunk_id),
        )
    return cursor.rowcount > 0


def load_context_cache(doc_id: str, text_hashes: list[str]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    unique = list(dict.fromkeys(text_hashes))
    if not unique:
        return found
    with db.connect() as connection:
        for start in range(0, len(unique), _QUERY_BATCH):
            batch = unique[start : start + _QUERY_BATCH]
            placeholders = ", ".join("?" for _ in batch)
            rows = connection.execute(
                "SELECT text_hash, context, model FROM chunk_context_cache"
                f" WHERE doc_id = ? AND text_hash IN ({placeholders})",
                (doc_id, *batch),
            ).fetchall()
            for row in rows:
                found[str(row["text_hash"])] = {
                    "context": str(row["context"]),
                    "model": row["model"],
                }
    return found


def save_context_cache(doc_id: str, text_hash: str, context: str, model: str) -> None:
    with db.transaction() as connection:
        connection.execute(
            "INSERT INTO chunk_context_cache (doc_id, text_hash, context, model, created_at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(doc_id, text_hash) DO UPDATE SET context = excluded.context,"
            " model = excluded.model, created_at = excluded.created_at",
            (doc_id, text_hash, context, model, db.utcnow()),
        )


def record_llm_usage(
    *,
    purpose: str,
    doc_id: str | None,
    model: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cached_tokens: int = 0,
) -> None:
    with db.transaction() as connection:
        connection.execute(
            "INSERT INTO llm_usage"
            " (purpose, doc_id, model, prompt_tokens, completion_tokens, cached_tokens, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                purpose,
                doc_id,
                model,
                max(0, int(prompt_tokens)),
                max(0, int(completion_tokens)),
                max(0, int(cached_tokens)),
                db.utcnow(),
            ),
        )


def llm_usage_summary(purpose: str) -> dict[str, int | float]:
    with db.connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS requests, COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,"
            " COALESCE(SUM(completion_tokens), 0) AS completion_tokens,"
            " COALESCE(SUM(cached_tokens), 0) AS cached_tokens"
            " FROM llm_usage WHERE purpose = ?",
            (purpose,),
        ).fetchone()
    prompt = int(row["prompt_tokens"])
    cached = int(row["cached_tokens"])
    return {
        "requests": int(row["requests"]),
        "prompt_tokens": prompt,
        "completion_tokens": int(row["completion_tokens"]),
        "cached_tokens": cached,
        "cache_read_ratio": round(cached / prompt, 4) if prompt else 0.0,
    }


def context_totals() -> dict[str, Any]:
    with db.connect() as connection:
        documents = connection.execute(
            "SELECT context_state, COUNT(*) AS count FROM documents"
            " WHERE status = 'ready' GROUP BY context_state"
        ).fetchall()
        chunks = connection.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(context != ''), 0) AS with_context FROM chunks"
        ).fetchone()
    states = {state: 0 for state in CONTEXT_STATES}
    for row in documents:
        state = str(row["context_state"])
        if state not in states:
            state = "none"
        states[state] += int(row["count"])
    return {
        "documents": {"total": sum(states.values()), **states},
        "chunks": {
            "total": int(chunks["total"]),
            "with_context": int(chunks["with_context"]),
        },
    }



def load_document_safe(doc_id: str) -> dict[str, Any] | None:
    try:
        return load_document(doc_id)
    except DocumentNotFound:
        return None


def find_document_by_external_ref(provider: str, attachment_key: str) -> dict[str, Any] | None:
    """Return an existing document linked to a specific external attachment."""

    ensure_data_dirs()
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT * FROM documents WHERE external_source_json != '{}' ORDER BY created_at DESC"
        ).fetchall()
    for row in rows:
        meta = _meta_from_row(row)
        ext = meta.get("external_source")
        if (
            isinstance(ext, dict)
            and ext.get("provider") == provider
            and ext.get("attachment_key") == attachment_key
        ):
            return meta
    return None


def document_is_available(doc_id: str) -> bool:
    document = load_document_safe(doc_id)
    if document is None:
        return False
    return source_path(doc_id, document["format"]).is_file()


# --- legacy JSON directories ------------------------------------------------


def import_legacy_documents() -> int:
    """Import ``meta.json`` + ``chunks.json`` directories that SQLite has not seen."""

    ensure_data_dirs()
    imported = 0
    for entry in sorted(paths.DOCS_DIR.iterdir()):
        if not entry.is_dir() or not is_valid_doc_id(entry.name):
            continue
        meta_file = entry / META_FILENAME
        chunks_file = entry / CHUNKS_FILENAME
        if not meta_file.is_file() or not chunks_file.is_file():
            continue
        try:
            if load_document_safe(entry.name) is not None:
                continue
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            chunks = json.loads(chunks_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("Skipping unreadable legacy document directory %s", entry.name)
            continue
        if not isinstance(meta, dict) or not isinstance(chunks, list) or meta.get("id") != entry.name:
            continue

        source = entry / PDF_FILENAME
        if not source.is_file():
            logger.warning("Legacy document %s has no source file; skipping", entry.name)
            continue

        try:
            normalized = _normalize_legacy_chunks(chunks)
            pages = int(meta.get("pages") or 0)
        except (ValueError, TypeError):
            logger.warning("Skipping malformed legacy document directory %s", entry.name)
            continue
        try:
            save_document(
                doc_id=entry.name,
                source_bytes=source.read_bytes(),
                meta={
                    "name": str(meta.get("name") or entry.name),
                    "kind": _normalize_kind(str(meta.get("kind") or DEFAULT_MATERIAL_KIND)),
                    "format": "pdf",
                    "created_at": str(meta.get("created_at") or _public_timestamp()),
                    "pages": pages,
                    "parser": "legacy-pymupdf",
                },
                chunks=normalized,
                adopt_existing=True,
            )
        except Exception:
            if load_document_safe(entry.name) is not None:
                logger.info("Legacy document %s was already imported by another process", entry.name)
                continue
            logger.exception("Could not import legacy document %s", entry.name)
            continue
        imported += 1
    return imported


def _normalize_legacy_chunks(chunks: list[Any]) -> list[dict[str, Any]]:
    """Re-index legacy chunks per page and give each one its selectors."""

    by_page: dict[int, list[dict[str, Any]]] = {}
    for chunk in chunks:
        if not isinstance(chunk, dict) or not isinstance(chunk.get("text"), str):
            continue
        page = int(chunk.get("page", 0) or 0)
        bboxes = _normalize_bboxes(chunk.get("bboxes"))
        if page < 1 or not chunk["text"].strip():
            continue
        by_page.setdefault(page, []).append({"text": chunk["text"], "bboxes": bboxes})

    result: list[dict[str, Any]] = []
    for page in sorted(by_page):
        siblings = by_page[page]
        for index, item in enumerate(siblings):
            result.append(
                {
                    "page": page,
                    "idx": index,
                    "text": item["text"],
                    "bboxes": item["bboxes"],
                    "selectors": annotations.pdf_selectors(page, item["bboxes"]),
                }
            )
    chunking.add_text_quotes(result)
    return result


# --- annotations -----------------------------------------------------------


def list_annotations(doc_id: str) -> list[dict[str, Any]]:
    load_document(doc_id)
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT annotation_json FROM annotations WHERE doc_id = ? ORDER BY created_at, id", (doc_id,)
        ).fetchall()
    return [json.loads(row["annotation_json"]) for row in rows]


def save_annotation(doc_id: str, annotation: dict[str, Any], *, annotation_id: str, created_at: str) -> None:
    with db.transaction() as connection:
        connection.execute(
            "INSERT INTO annotations (id, doc_id, created_at, updated_at, annotation_json) VALUES (?, ?, ?, ?, ?)",
            (annotation_id, doc_id, created_at, db.utcnow(), json.dumps(annotation, ensure_ascii=False)),
        )


def load_annotation(doc_id: str, annotation_id: str) -> dict[str, Any] | None:
    load_document(doc_id)
    with db.connect() as connection:
        row = connection.execute(
            "SELECT annotation_json FROM annotations WHERE doc_id = ? AND id = ?",
            (doc_id, annotation_id),
        ).fetchone()
    if row is None:
        return None
    return json.loads(row["annotation_json"])


def update_annotation(
    doc_id: str,
    annotation_id: str,
    annotation: dict[str, Any],
    *,
    updated_at: str,
) -> bool:
    with db.transaction() as connection:
        cursor = connection.execute(
            "UPDATE annotations SET updated_at = ?, annotation_json = ? WHERE doc_id = ? AND id = ?",
            (updated_at, json.dumps(annotation, ensure_ascii=False), doc_id, annotation_id),
        )
    return cursor.rowcount > 0


def delete_annotation(doc_id: str, annotation_id: str) -> bool:
    with db.transaction() as connection:
        cursor = connection.execute(
            "DELETE FROM annotations WHERE doc_id = ? AND id = ?", (doc_id, annotation_id)
        )
    return cursor.rowcount > 0


# --- helpers ---------------------------------------------------------------


def _normalize_kind(kind: str) -> str:
    value = str(kind).strip().lower()
    return value if value in MATERIAL_KINDS else DEFAULT_MATERIAL_KIND


def _public_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _meta_from_row(row: Any) -> dict[str, Any]:
    meta = {field: row[field] for field in _META_FIELDS}
    if meta["kind"] not in MATERIAL_KINDS:
        meta["kind"] = DEFAULT_MATERIAL_KIND
    raw_external = row["external_source_json"] if "external_source_json" in row.keys() else "{}"
    try:
        parsed_external = json.loads(raw_external or "{}")
    except ValueError:
        parsed_external = {}
    meta["external_source"] = parsed_external if isinstance(parsed_external, dict) and parsed_external else None
    return meta


def _chunk_from_row(row: Any) -> dict[str, Any]:
    chunk: dict[str, Any] = {
        "id": str(row["id"]),
        "doc_id": str(row["doc_id"]),
        "doc_name": str(row["doc_name"]),
        "page": int(row["page"]),
        "text": str(row["text"]),
        "bboxes": json.loads(row["bboxes_json"]),
    }
    if row["cfi"]:
        chunk["cfi"] = str(row["cfi"])
    if row["heading"]:
        chunk["heading"] = str(row["heading"])
    if row["context"]:
        chunk["context"] = str(row["context"])
    return chunk


def _normalize_bboxes(value: Any) -> list[list[float]]:
    if not isinstance(value, list):
        return []
    boxes: list[list[float]] = []
    for bbox in value:
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            try:
                box = [float(coordinate) for coordinate in bbox]
            except (TypeError, ValueError):
                continue
            if box[0] < box[2] and box[1] < box[3]:
                boxes.append([round(min(1.0, max(0.0, v)), 4) for v in box])
    return boxes


def _insert_chunks(connection: Any, doc_id: str, chunks: list[dict[str, Any]]) -> None:
    rows = []
    for index, chunk in enumerate(chunks):
        page = int(chunk.get("page", 1) or 1)
        text = str(chunk.get("text", ""))
        bboxes = _normalize_bboxes(chunk.get("bboxes"))
        selectors = chunk.get("selectors")
        if not isinstance(selectors, list):
            selectors = [
                *annotations.pdf_selectors(page, bboxes),
                annotations.text_quote_selector(
                    text,
                    before=str(chunks[index - 1].get("text", "")) if index > 0 else "",
                    after=str(chunks[index + 1].get("text", "")) if index + 1 < len(chunks) else "",
                ),
            ]
        rows.append(
            (
                str(chunk.get("id") or f"{doc_id}_p{page}_{chunk.get('idx', index)}"),
                doc_id,
                page,
                int(chunk.get("idx", index)),
                text,
                json.dumps(bboxes, ensure_ascii=False, separators=(",", ":")),
                chunk.get("cfi") or None,
                (str(chunk["heading"])[:300] if chunk.get("heading") else None),
                json.dumps(selectors, ensure_ascii=False, separators=(",", ":")),
            )
        )
    connection.executemany(
        "INSERT INTO chunks (id, doc_id, page, idx, text, bboxes_json, cfi, heading, selectors_json)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )


def _delete_chunks(connection: Any, doc_id: str) -> None:
    connection.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
