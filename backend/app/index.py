"""LanceDB search index: native full-text search plus optional vectors.

Only the worker writes. The API reads through a fresh handle every time: a
reused LanceDB handle stays pinned to the version it opened at and would
never see rows the worker has just added.

The full-text index uses the built-in ICU tokenizer. The default ``simple``
tokenizer splits only on whitespace and punctuation, so a Chinese query such
as ``梯度`` silently matches nothing.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import timedelta
from typing import Any
from pathlib import Path

import lancedb
import pyarrow as pa
from lancedb.index import FTS
from lancedb.rerankers import RRFReranker

from . import db, paths, store

logger = logging.getLogger(__name__)

TABLE_NAME = "chunks"
FTS_COLUMN = "text"
VECTOR_COLUMN = "vector"
FTS_BASE_TOKENIZER = "icu"
DEFAULT_DIM = 1024

# Characters the full-text query grammar treats as operators or grouping.
_QUERY_SYNTAX = set('"+-()~*^[]{}!:|\\&<>')
_FORMULA_PLACEHOLDER = "（此处为公式，未转写为文本；可用「框选提问」查看）"
_CJK_CLASS = f"[{chr(0x4E00)}-{chr(0x9FFF)}]"
# PDF and OCR line breaks often split Chinese words with spaces or newlines
# (e.g. "欧姆 定律", "电\n动势"); collapse whitespace only between Han chars
# while keeping Latin word spacing intact.
_CJK_INTERNAL_WS_RE = re.compile(f"(?<={_CJK_CLASS})[ \\t\\n]+(?={_CJK_CLASS})")


def normalize_index_text(text: str, *, strip_placeholder: bool = False) -> str:
    """Clean index-only text without mutating stored chunk text."""

    value = text.replace(_FORMULA_PLACEHOLDER, " ") if strip_placeholder else text
    return _CJK_INTERNAL_WS_RE.sub("", value).strip()


class IndexUnavailable(RuntimeError):
    """Raised when the index has not been built yet."""


# --- settings shared by API and worker --------------------------------------


def _setting(key: str, default: str | None = None) -> str | None:
    with db.connect() as connection:
        try:
            row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        except sqlite3.OperationalError:
            return default
    return str(row["value"]) if row is not None else default


def _set_setting(key: str, value: str) -> None:
    with db.transaction() as connection:
        connection.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = ?",
            (key, value, value),
        )


def index_dim() -> int:
    try:
        return max(1, int(_setting("embedding_dim", str(DEFAULT_DIM)) or DEFAULT_DIM))
    except ValueError:
        return DEFAULT_DIM


def embedding_signature() -> str | None:
    return _setting("embedding_signature")


def sanitize_query(text: str) -> str:
    """Strip query-syntax characters; a question is plain text, not a query language."""

    cleaned = "".join(" " if character in _QUERY_SYNTAX else character for character in text)
    return " ".join(cleaned.split())


def index_text(chunk: dict[str, Any]) -> str:
    """The text that gets indexed.

    A generated context comes first: it names the section and topic a
    paragraph belongs to, so "上述方法" stays findable. The heading is the
    parser's own signal and remains useful when context is absent.
    """

    parts: list[str] = []
    context = normalize_index_text(str(chunk.get("context") or ""))
    if context:
        parts.append(context)
    heading = normalize_index_text(str(chunk.get("heading") or ""))
    if heading:
        parts.append(heading)
    body = normalize_index_text(str(chunk.get("text", "")), strip_placeholder=True)
    if body:
        parts.append(body)
    return "\n".join(parts)


# --- the index --------------------------------------------------------------


def _schema(dim: int) -> pa.Schema:
    return pa.schema(
        [
            pa.field("id", pa.string()),
            pa.field("doc_id", pa.string()),
            pa.field("page", pa.int32()),
            pa.field(FTS_COLUMN, pa.string()),
            pa.field(VECTOR_COLUMN, pa.list_(pa.float32(), dim)),
        ]
    )


def current() -> "SearchIndex":
    """The index for the configured data directory (stateless; cheap to make)."""

    return SearchIndex(paths.LANCEDB_DIR)


class SearchIndex:
    """Thin wrapper over one LanceDB table.

    Handles are never cached. Opening one costs well under a millisecond, and
    a fresh handle always sees the latest version, so there is no stale
    read and nothing to share between threads.
    """

    def __init__(self, uri: Path | str) -> None:
        self.uri = str(uri)

    def _connect(self) -> Any:
        return lancedb.connect(self.uri, read_consistency_interval=timedelta(0))

    def table(self, *, create: bool = False) -> Any:
        """A new table handle, or None when the index has not been built."""

        database = self._connect()
        if database.table_exists([TABLE_NAME]):
            return database.open_table(TABLE_NAME)
        if create:
            return database.create_table(TABLE_NAME, schema=_schema(index_dim()))
        return None

    def drop(self) -> None:
        if Path(self.uri).is_dir():
            database = self._connect()
            if database.table_exists([TABLE_NAME]):
                database.drop_table(TABLE_NAME)

    def has_document(self, doc_id: str) -> bool:
        """Whether the search table currently holds indexed rows for ``doc_id``."""

        if not store.is_valid_doc_id(doc_id):
            return False
        table = self.table()
        if table is None or not self._has_full_text(table):
            return False
        return table.count_rows(f"doc_id = '{doc_id}'") > 0

    def vector_dim(self) -> int | None:
        table = self.table()
        if table is None:
            return None
        return table.schema.field(VECTOR_COLUMN).type.list_size

    # -- writing (worker only) --

    def replace_document(
        self,
        doc_id: str,
        chunks: list[dict[str, Any]],
        vectors: list[list[float]] | None = None,
    ) -> int:
        """Rewrite one document's rows. With ``vectors`` (one per chunk) they
        become searchable semantically; without, the rows are full-text only."""

        table = self.table(create=True)
        if table is None:
            raise IndexUnavailable("search table could not be created")
        if not store.is_valid_doc_id(doc_id):
            raise ValueError(f"invalid doc id: {doc_id!r}")

        dim = self.vector_dim() or index_dim()
        if vectors is not None:
            if len(vectors) != len(chunks):
                raise ValueError("vectors and chunks must have the same length")
            if any(len(vector) != dim for vector in vectors):
                raise ValueError(f"embedding dimension {len(vectors[0]) if vectors else 0} != index dimension {dim}")

        rows = []
        for position, chunk in enumerate(chunks):
            vector = vectors[position] if vectors is not None else [0.0] * dim
            rows.append(
                {
                    "id": str(chunk["id"]),
                    "doc_id": doc_id,
                    "page": int(chunk.get("page", 1)),
                    FTS_COLUMN: index_text(chunk),
                    VECTOR_COLUMN: vector,
                }
            )

        table.delete(f"doc_id = '{doc_id}'")
        if rows:
            table.add(pa.Table.from_pylist(rows, schema=_schema(dim)))
        self._ensure_full_text(table)
        return len(rows)

    def remove_document(self, doc_id: str) -> None:
        table = self.table()
        if table is not None and store.is_valid_doc_id(doc_id):
            table.delete(f"doc_id = '{doc_id}'")

    def rebuild(self, *, dim: int | None = None) -> int:
        """Recreate the table from SQLite. Vectors are not carried over."""

        dim = dim or index_dim()
        self.drop()
        self._connect().create_table(TABLE_NAME, schema=_schema(dim))
        total = 0
        for document in store.list_documents():
            if document["chunk_count"] > 0 and document["status"] == "ready":
                total += self.replace_document(document["id"], store.load_chunks(document["id"]))
        return total

    @staticmethod
    def _has_full_text(table: Any) -> bool:
        return any(
            config.index_type == "FTS" and FTS_COLUMN in config.columns for config in table.list_indices()
        )

    def _ensure_full_text(self, table: Any) -> None:
        if not self._has_full_text(table):
            table.create_index(FTS_COLUMN, config=FTS(base_tokenizer=FTS_BASE_TOKENIZER))

    # -- reading (API) --

    def search(
        self,
        query: str,
        doc_ids: list[str],
        *,
        top_k: int,
        query_vector: list[float] | None = None,
    ) -> list[str]:
        """Ranked chunk ids across the selected documents."""

        table = self.table()
        if table is None:
            raise IndexUnavailable("search index has not been built")

        if not self._has_full_text(table):
            raise IndexUnavailable("search index has not been built")

        scope = sorted({doc_id for doc_id in doc_ids if store.is_valid_doc_id(doc_id)})
        if not scope:
            return []
        where = "doc_id IN (" + ", ".join(f"'{doc_id}'" for doc_id in scope) + ")"
        words = sanitize_query(query)

        builder: Any | None = None
        if query_vector is not None:
            builder = (
                table.search(query_type="hybrid", vector_column_name=VECTOR_COLUMN)
                .vector(query_vector)
                .text(words)
                .where(where)
                .rerank(RRFReranker())
            )
        elif words:
            builder = table.search(words, query_type="fts").where(where)

        if builder is None:
            return []
        rows = builder.limit(top_k).to_list()
        return [str(row["id"]) for row in rows]


# --- model adoption (worker only) -------------------------------------------


def adopt_embedding_model(signature: str, dim: int) -> bool:
    """Record which embedding model owns the stored vectors.

    Returns True when the model changed: every stored vector is then invalid,
    so the table is rebuilt at the new dimension and documents drop back to
    full-text-only until they are embedded again.
    """

    same_model = embedding_signature() == signature and index_dim() == dim
    if same_model:
        return False

    index = current()
    index.rebuild(dim=dim)
    with db.transaction() as connection:
        connection.execute("UPDATE documents SET index_state = 'fts' WHERE index_state = 'vector'")
    _set_setting("embedding_signature", signature)
    _set_setting("embedding_dim", str(dim))
    return True


def forget_embedding_model() -> None:
    with db.transaction() as connection:
        connection.execute("DELETE FROM settings WHERE key IN ('embedding_signature', 'embedding_dim')")


def documents_missing_from_index() -> list[dict[str, Any]]:
    return [document for document in store.list_documents() if document["index_state"] == "none"]
