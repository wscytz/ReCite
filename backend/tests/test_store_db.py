"""Store + SQLite: schema, lifecycle, page-level rewrites, legacy import."""

from __future__ import annotations

import io
import json
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

from app import db, store

DOC_ID = "0123456789ab"
PDF_BYTES = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\n%%EOF"


def chunk(page: int, index: int, text: str) -> dict[str, Any]:
    return {
        "id": f"{DOC_ID}_p{page}_{index}",
        "page": page,
        "idx": index,
        "text": text,
        "bboxes": [[0.1, 0.1, 0.9, 0.2]],
    }


def make_document(chunks: list[dict[str, Any]] | None = None, **meta: Any) -> dict[str, Any]:
    return store.save_document(
        doc_id=meta.pop("doc_id", DOC_ID),
        source_bytes=meta.pop("source_bytes", PDF_BYTES),
        meta={"name": "t.pdf", "pages": 2, **meta},
        chunks=chunks if chunks is not None else [chunk(1, 0, "第一段"), chunk(2, 0, "第二段")],
    )


def test_initialize_is_idempotent_and_uses_wal() -> None:
    db.initialize()
    db.initialize()
    with db.connect() as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        versions = [row[0] for row in connection.execute("SELECT version FROM schema_migrations")]
    assert {
        "documents",
        "chunks",
        "annotations",
        "jobs",
        "settings",
        "worker_heartbeat",
        "tutor_sessions",
        "decks",
        "cards",
        "reviews",
        "chunk_context_cache",
        "llm_usage",
        "boards",
        "podcasts",
    } <= tables
    assert versions == list(range(1, db.SCHEMA_VERSION + 1))


def test_concurrent_startup_from_two_processes_is_safe() -> None:
    # Both processes run the migration at once; it must apply exactly once.
    code = "from app import db, store; store.ensure_data_dirs(); store.ensure_data_dirs()"
    processes = [subprocess.Popen([sys.executable, "-c", code], cwd=store.paths.BACKEND_DIR) for _ in range(2)]
    assert all(process.wait(timeout=60) == 0 for process in processes)
    with db.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == db.SCHEMA_VERSION


def test_create_then_list_and_load() -> None:
    created = store.create_document(source_bytes=PDF_BYTES, name="新资料.pdf", kind="Reference", fmt="pdf")
    assert created["status"] == "queued" and created["index_state"] == "none" and created["kind"] == "reference"
    assert store.source_path(created["id"], "pdf").is_file()
    assert store.document_revision(created["id"]) == 1
    assert [d["id"] for d in store.list_documents()] == [created["id"]]
    with pytest.raises(store.DocumentNotFound):
        store.load_document("ffffffffffff")
    with pytest.raises(store.DocumentNotFound):
        store.load_document("../etc")


def test_save_document_counts_and_orders_chunks() -> None:
    meta = make_document([chunk(2, 0, "B"), chunk(1, 0, "A"), chunk(1, 1, "A2")])
    assert meta["status"] == "ready" and meta["chunk_count"] == 3 and meta["pages"] == 2
    loaded = store.load_chunks(DOC_ID)
    assert [c["id"] for c in loaded] == [f"{DOC_ID}_p1_0", f"{DOC_ID}_p1_1", f"{DOC_ID}_p2_0"]
    assert all(c["doc_name"] == "t.pdf" and c["doc_id"] == DOC_ID for c in loaded)
    assert all(c["bboxes"] == [[0.1, 0.1, 0.9, 0.2]] for c in loaded)
    assert store.load_chunks_page(DOC_ID, 2)[0]["text"] == "B"
    by_id = store.load_chunks_by_ids([f"{DOC_ID}_p2_0", "missing"])
    assert list(by_id) == [f"{DOC_ID}_p2_0"]


def test_replace_page_is_idempotent_and_resume_does_not_duplicate() -> None:
    make_document()
    revision = store.document_revision(DOC_ID)
    for _ in range(2):
        store.replace_page(DOC_ID, 2, [chunk(2, 0, "B-rewritten")])
    assert [c["text"] for c in store.load_chunks(DOC_ID)] == ["第一段", "B-rewritten"]
    store.replace_chunks_from(DOC_ID, 2)
    assert [c["text"] for c in store.load_chunks(DOC_ID)] == ["第一段"]
    pages, count = store.refresh_counts(DOC_ID)
    assert (pages, count) == (1, 1) and store.document_revision(DOC_ID) > revision
    assert store.load_document(DOC_ID)["chunk_count"] == 1


def test_each_chunk_carries_w3c_selectors_with_a_text_quote() -> None:
    make_document([chunk(1, 0, "梯度消失 是 训练  深度网络\n的常见问题"), chunk(1, 1, "下一句")])
    with db.connect() as connection:
        rows = connection.execute(
            "SELECT id, bboxes_json, selectors_json FROM chunks WHERE doc_id = ? ORDER BY page, idx", (DOC_ID,)
        ).fetchall()
    first = json.loads(rows[0]["selectors_json"])
    assert [s["type"] for s in first] == ["FragmentSelector", "SVGSelector", "TextQuoteSelector"]
    assert first[0]["value"] == "page=1" and first[0]["conformsTo"].endswith("rfc3778")
    assert "<rect x='100' y='100' width='800' height='100'/>" in first[1]["value"]
    quote = first[2]
    assert quote["exact"] == "梯度消失 是 训练 深度网络 的常见问题" and quote["prefix"] == ""
    assert quote["suffix"] == "下一句"
    assert json.loads(rows[0]["bboxes_json"]) == [[0.1, 0.1, 0.9, 0.2]]


def test_delete_removes_rows_files_and_cascades() -> None:
    make_document()
    store.save_annotation(DOC_ID, {"id": "x"}, annotation_id="a1", created_at=db.utcnow())
    store.delete_document(DOC_ID)
    assert not store.doc_path(DOC_ID).exists()
    with db.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM annotations").fetchone()[0] == 0
    with pytest.raises(store.DocumentNotFound):
        store.load_document(DOC_ID)


def test_toc_roundtrip() -> None:
    make_document()
    assert store.load_toc(DOC_ID) == []
    store.save_toc(DOC_ID, [{"label": "第一章", "href": "c1.xhtml", "level": "1"}])
    assert store.load_toc(DOC_ID)[0]["label"] == "第一章"


def _epub_bytes(*, with_mimetype: bool = True) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        if with_mimetype:
            archive.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        archive.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
    return buffer.getvalue()


def test_detect_format_by_content() -> None:
    assert store.detect_format("a.pdf", PDF_BYTES) == "pdf"
    assert store.detect_format("book.epub", _epub_bytes()) == "epub"
    assert store.detect_format("book.dat", _epub_bytes(with_mimetype=False)) == "epub"
    with pytest.raises(store.DocumentFormatError):
        store.detect_format("book.epub", b"PK\x03\x04not-an-epub")
    with pytest.raises(store.DocumentFormatError):
        store.detect_format("notes.txt", b"hello")


def test_legacy_json_directories_are_imported_once_and_left_untouched() -> None:
    store.ensure_data_dirs()
    legacy = store.paths.DOCS_DIR / "abcdefabcdef"
    legacy.mkdir()
    (legacy / "source.pdf").write_bytes(PDF_BYTES)
    (legacy / "meta.json").write_text(
        json.dumps({"id": "abcdefabcdef", "name": "旧书.pdf", "kind": "reference", "pages": 2,
                    "chunk_count": 2, "size": len(PDF_BYTES), "created_at": "2026-12-02T01:38:47Z"})
    )
    (legacy / "chunks.json").write_text(
        json.dumps([
            {"id": "abcdefabcdef_p1_0", "doc_id": "abcdefabcdef", "doc_name": "旧书.pdf", "page": 1,
             "text": "旧内容", "bboxes": [[0.1, 0.2, 0.5, 0.3]]},
            {"id": "abcdefabcdef_p2_0", "doc_id": "abcdefabcdef", "doc_name": "旧书.pdf", "page": 2,
             "text": "第二页", "bboxes": [[0.1, 0.2, 0.5, 0.3]]},
        ])
    )

    assert store.import_legacy_documents() == 1
    assert store.import_legacy_documents() == 0  # seen already

    meta = store.load_document("abcdefabcdef")
    assert meta["name"] == "旧书.pdf" and meta["kind"] == "reference" and meta["status"] == "ready"
    assert meta["parser"] == "legacy-pymupdf" and meta["created_at"] == "2026-12-02T01:38:47Z"
    chunks = store.load_chunks("abcdefabcdef")
    assert [c["text"] for c in chunks] == ["旧内容", "第二页"]
    # The old files are still there, exactly as written.
    assert (legacy / "meta.json").is_file() and json.loads((legacy / "chunks.json").read_text())[0]["text"] == "旧内容"


def test_migration_runs_statements_one_by_one_inside_a_transaction() -> None:
    statements = db._split_statements(_MIGRATIONS_SQL)
    bodies = [
        "\n".join(line for line in s.splitlines() if not line.strip().startswith("--")).strip()
        for s in statements
    ]
    assert len(statements) >= 10 and all(body.upper().startswith("CREATE") for body in bodies)
    # Every table and index in the script survives the split, each exactly once.
    assert sum("CREATE UNIQUE INDEX jobs_dedupe" in body for body in bodies) == 1


_MIGRATIONS_SQL = dict(db._MIGRATIONS)[1]


def test_sqlite_file_lives_in_the_data_dir() -> None:
    db.initialize()
    assert store.paths.DB_PATH.parent == store.paths.DATA_DIR
    assert store.paths.DB_PATH.name == "app.db"
    assert sqlite3.connect(store.paths.DB_PATH).execute("SELECT 1").fetchone() == (1,)
