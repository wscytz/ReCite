"""Small JSON-on-disk document store. No database required."""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BACKEND_DIR / "data"
DOCS_DIR = DATA_DIR / "docs"

MATERIAL_KINDS = frozenset({"textbook", "reference"})
DEFAULT_MATERIAL_KIND = "textbook"

META_FILENAME = "meta.json"
CHUNKS_FILENAME = "chunks.json"
PDF_FILENAME = "source.pdf"

_DOC_ID_RE = re.compile(r"^[a-f0-9]{12}$")


class DocumentNotFound(Exception):
    """Raised when a document id does not exist in the store."""


def ensure_data_dirs() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)


def new_doc_id() -> str:
    while True:
        doc_id = uuid4().hex[:12]
        if not doc_path(doc_id).exists():
            return doc_id


def is_valid_doc_id(doc_id: str) -> bool:
    return bool(_DOC_ID_RE.fullmatch(doc_id))


def doc_path(doc_id: str) -> Path:
    if not is_valid_doc_id(doc_id):
        raise DocumentNotFound(doc_id)
    return DOCS_DIR / doc_id


def chunks_path(doc_id: str) -> Path:
    return doc_path(doc_id) / CHUNKS_FILENAME


def pdf_path(doc_id: str) -> Path:
    return doc_path(doc_id) / PDF_FILENAME


def save_document(
    *,
    doc_id: str,
    pdf_bytes: bytes,
    meta: dict[str, Any],
    chunks: list[dict[str, Any]],
) -> None:
    """Write a complete document directory atomically."""

    ensure_data_dirs()
    destination = doc_path(doc_id)
    if destination.exists():
        raise FileExistsError(doc_id)

    temporary = DOCS_DIR / f".{doc_id}.{uuid4().hex}.tmp"
    try:
        temporary.mkdir(parents=False)
        (temporary / PDF_FILENAME).write_bytes(pdf_bytes)
        _write_json(temporary / META_FILENAME, meta)
        _write_json(temporary / CHUNKS_FILENAME, chunks)
        os.replace(temporary, destination)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def list_documents() -> list[dict[str, Any]]:
    ensure_data_dirs()
    documents: list[dict[str, Any]] = []

    for entry in DOCS_DIR.iterdir():
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        meta_file = entry / META_FILENAME
        try:
            with meta_file.open("r", encoding="utf-8") as handle:
                meta = json.load(handle)
            if isinstance(meta, dict) and meta.get("id") == entry.name:
                if meta.get("kind") not in MATERIAL_KINDS:
                    meta["kind"] = DEFAULT_MATERIAL_KIND
                documents.append(meta)
        except (OSError, ValueError):
            continue

    documents.sort(key=lambda item: str(item.get("created_at", "")), reverse=True)
    return documents


def load_document(doc_id: str) -> dict[str, Any]:
    meta_file = doc_path(doc_id) / META_FILENAME
    try:
        with meta_file.open("r", encoding="utf-8") as handle:
            meta = json.load(handle)
    except (OSError, ValueError) as exc:
        raise DocumentNotFound(doc_id) from exc

    if not isinstance(meta, dict):
        raise DocumentNotFound(doc_id)
    if meta.get("kind") not in MATERIAL_KINDS:
        meta["kind"] = DEFAULT_MATERIAL_KIND
    return meta


def load_chunks(doc_id: str) -> list[dict[str, Any]]:
    path = chunks_path(doc_id)
    try:
        with path.open("r", encoding="utf-8") as handle:
            chunks = json.load(handle)
    except (OSError, ValueError) as exc:
        raise DocumentNotFound(doc_id) from exc

    if not isinstance(chunks, list):
        raise DocumentNotFound(doc_id)
    return chunks


def document_is_available(doc_id: str) -> bool:
    return pdf_path(doc_id).is_file() and chunks_path(doc_id).is_file()


def _write_json(path: Path, payload: Any) -> None:
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
