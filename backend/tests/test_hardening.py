"""Regression tests for security, durability, desktop config and contract hardening."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import (
    __version__,
    cards,
    db,
    doctor,
    embeddings,
    export,
    handlers,
    index,
    jobs,
    llm,
    main as main_module,
    markdown,
    mcp_server,
    obsidian,
    paths,
    rerank,
    retrieval,
    store,
    worker,
    zotero,
    zotero_sync,
)

PDF_BYTES = b"%PDF-1.4\n1 0 obj <<>> endobj\ntrailer <<>>\n%%EOF\n"


def _seed_ready_doc(
    doc_id: str = "a1b2c3d4e5f6",
    *,
    text: str = "梯度下降用于最小化损失函数。",
    external_source: dict[str, Any] | None = None,
    index_state: str = "fts",
) -> dict[str, Any]:
    doc = store.save_document(
        doc_id=doc_id,
        source_bytes=PDF_BYTES,
        meta={"name": "notes.pdf", "kind": "textbook", "format": "pdf", "pages": 1, "parser": "pymupdf"},
        chunks=[{"page": 1, "text": text, "bboxes": [[0.1, 0.1, 0.8, 0.2]]}],
    )
    if external_source:
        with db.transaction() as conn:
            conn.execute(
                "UPDATE documents SET external_source_json = ? WHERE id = ?",
                (json.dumps(external_source), doc_id),
            )
    if index_state != "none":
        store.update_document(doc_id, index_state=index_state)
    return store.load_document(doc_id)


# --- desktop .env path & precedence -----------------------------------------


def test_load_env_files_reads_explicit_desktop_env_without_clobbering_process_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_root = tmp_path / "ReCite"
    app_root.mkdir()
    env_file = app_root / ".env"
    env_file.write_text("OPENAI_MODEL=from-desktop-env\nREADER_URL=http://127.0.0.1:8000\n", encoding="utf-8")

    monkeypatch.setenv("READER_ENV_FILE", str(env_file))
    monkeypatch.setenv("READER_URL", "http://127.0.0.1:9000")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)

    paths.load_env_files()

    assert paths.active_env_path() == env_file.resolve()
    # Process environment stays authoritative; unset keys load from READER_ENV_FILE.
    assert paths.os.environ["READER_URL"] == "http://127.0.0.1:9000"
    assert paths.os.environ["OPENAI_MODEL"] == "from-desktop-env"


# --- legacy import durability -----------------------------------------------


def test_adopt_existing_duplicate_insert_preserves_legacy_source_dir() -> None:
    doc_id = "112233445566"
    doc = store.create_document(source_bytes=PDF_BYTES, name="legacy.pdf", kind="textbook", fmt="pdf", doc_id=doc_id)
    source = store.source_path(doc["id"], "pdf")
    assert source.is_file()

    with pytest.raises(sqlite3.IntegrityError):
        store.create_document(
            source_bytes=PDF_BYTES,
            name="legacy.pdf",
            kind="textbook",
            fmt="pdf",
            doc_id=doc_id,
            adopt_existing=True,
        )

    assert source.is_file()
    assert source.read_bytes() == PDF_BYTES


def test_malformed_legacy_chunks_are_skipped_without_crashing_startup() -> None:
    store.ensure_data_dirs()
    bad_dir = paths.DOCS_DIR / "abcdef012345"
    bad_dir.mkdir(parents=True)
    (bad_dir / "source.pdf").write_bytes(PDF_BYTES)
    (bad_dir / "meta.json").write_text(json.dumps({"id": "abcdef012345", "name": "broken.pdf", "pages": "bad"}))
    (bad_dir / "chunks.json").write_text(json.dumps([{"page": "p1", "text": "hello", "bboxes": []}]))

    assert store.import_legacy_documents() == 0
    assert (bad_dir / "source.pdf").is_file()


# --- caller base_url must not inherit backend .env key ----------------------


def test_caller_custom_base_url_never_inherits_env_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    env_secret = "tok-" + "backend-" + "only"
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("OPENAI_API_KEY", env_secret)

    # Redirecting to another base_url must not receive the backend's key.
    redirected = llm.resolve_llm_config(
        body_api_key=None,
        body_base_url="https://other.example/v1",
        body_model="demo",
        header_api_key=None,
        header_base_url=None,
        header_model=None,
    )
    assert redirected.base_url == "https://other.example/v1"
    assert redirected.api_key == "local"
    assert redirected.api_key != env_secret

    # Same endpoint (or omitted base_url) still uses backend credentials.
    same = llm.resolve_llm_config(
        body_api_key=None,
        body_base_url=None,
        body_model="demo",
        header_api_key=None,
        header_base_url=None,
        header_model=None,
    )
    assert same.api_key == env_secret

    # Pointing back at default OpenAI while backend uses a custom gateway must
    # not borrow the gateway key or count as configured.
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:3425/v1")
    assert not llm.model_config_is_set(
        body_api_key=None,
        body_base_url="https://api.openai.com/v1",
        header_api_key=None,
        header_base_url=None,
    )


# --- HTTP security headers, CSP on /index.html, Origin & CORS ---------------


def test_index_html_carries_csp_and_api_rejects_remote_origin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><html><body>ok</body></html>", encoding="utf-8")
    monkeypatch.setattr(main_module, "FRONTEND_DIST", dist)

    with TestClient(main_module.app) as client:
        for path in ("/", "/index.html"):
            response = client.get(path)
            assert response.status_code == 200
            csp = response.headers.get("content-security-policy", "")
            assert "script-src 'self' 'wasm-unsafe-eval'" in csp
            assert "frame-ancestors 'none'" in csp
            assert response.headers.get("x-frame-options") == "DENY"

        blocked = client.post("/api/contextual/run", headers={"Origin": "https://evil.example"})
        assert blocked.status_code == 403

        allowed = client.get("/api/health", headers={"Origin": "http://127.0.0.1:8000"})
        assert allowed.status_code == 200

        preflight = client.options(
            "/api/cards/c1",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "PATCH",
            },
        )
        assert preflight.status_code == 200
        assert "PATCH" in preflight.headers.get("access-control-allow-methods", "")


# --- Zotero import lock prevents concurrent duplicates ----------------------


def test_concurrent_zotero_imports_share_lock_and_create_one_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def slow_fetch(key: str, *, config: Any = None) -> tuple[dict[str, Any], str]:
        await asyncio.sleep(0.03)
        return {"key": key, "parentItem": "PARENT01"}, "Paper"

    def fake_read(data: dict[str, Any], *, parent_title: str = "") -> tuple[str, str, bytes, str]:
        return "Paper.pdf", "pdf", PDF_BYTES, "imported_file"

    monkeypatch.setattr(zotero, "fetch_attachment", slow_fetch)
    monkeypatch.setattr(zotero, "read_attachment_bytes", fake_read)

    async def both() -> list[tuple[dict[str, Any], bool]]:
        return await asyncio.gather(
            zotero_sync.import_attachment("DUPKEY01", kind="reference"),
            zotero_sync.import_attachment("DUPKEY01", kind="reference", automatic=True),
        )

    results = asyncio.run(both())
    ids = {doc["id"] for doc, _ in results}
    flags = sorted(already for _, already in results)
    assert len(ids) == 1
    assert flags == [False, True]
    assert len(store.list_documents()) == 1


# --- MCP local-only search, ready scope, zotero_url -------------------------


def test_mcp_search_makes_no_network_calls_and_filters_unready_docs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ready = _seed_ready_doc(
        "a1b2c3d4e5f6",
        text="梯度下降算法逐步更新参数。",
        external_source={"provider": "zotero", "attachment_key": "ZOTPDF01"},
        index_state="vector",
    )
    queued = store.create_document(
        source_bytes=PDF_BYTES,
        name="queued.pdf",
        kind="reference",
        fmt="pdf",
        doc_id="f6e5d4c3b2a1",
        status="queued",
    )

    monkeypatch.setenv("EMBEDDING_MODEL", "text-embedding-test")
    monkeypatch.setenv("EMBEDDING_BASE_URL", "http://127.0.0.1:9999/v1")
    monkeypatch.setenv("RERANK_BASE_URL", "http://127.0.0.1:9999/v1")
    monkeypatch.setenv("RERANK_MODEL", "rerank-test")

    async def forbid_embed(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("MCP search must not call embeddings")

    async def forbid_rerank(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("MCP search must not call reranker")

    monkeypatch.setattr(embeddings, "embed_texts", forbid_embed)
    monkeypatch.setattr(rerank, "rerank", forbid_rerank)

    # Even with stale/missing LanceDB + vector/rerank configured, local_only works offline.
    payload = json.loads(asyncio.run(mcp_server.search_library("梯度")))
    assert len(payload["results"]) == 1
    assert payload["results"][0]["doc_id"] == ready["id"]

    # Explicit unready doc_id is ignored rather than searched.
    unready_payload = json.loads(asyncio.run(mcp_server.search_library("梯度", doc_ids=[queued["id"]])))
    assert unready_payload["results"] == []

    # list_documents exposes zotero_url for Zotero PDFs.
    listed = json.loads(mcp_server.list_documents())
    by_id = {item["id"]: item for item in listed}
    assert by_id[ready["id"]]["zotero_url"] == "zotero://open-pdf/library/items/ZOTPDF01"
    assert by_id[queued["id"]]["zotero_url"] is None
    assert main_module.app.version == __version__
    assert mcp_server.mcp.version == __version__


# --- contextual failure never auto-retries; worker crash updates document ---


def _job_status(job_id: str) -> str:
    with db.connect() as conn:
        row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
    assert row is not None
    return str(row["status"])


def test_contextual_failure_does_not_auto_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    doc = _seed_ready_doc()
    monkeypatch.setenv("CONTEXTUAL_RETRIEVAL", "1")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9999/v1")
    monkeypatch.setenv("OPENAI_MODEL", "demo")

    async def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("upstream down")

    monkeypatch.setattr(handlers.contextual, "generate_one", boom)

    job_id = handlers.enqueue_contextualize(doc["id"])
    claimed = jobs.claim()
    assert claimed is not None and claimed.id == job_id

    outcome = worker.execute(claimed)
    assert outcome == "failed"
    assert _job_status(job_id) == "failed"
    assert store.load_document(doc["id"])["context_state"] == "failed"


def test_worker_repair_marks_exhausted_crashed_job_and_missing_source_failed() -> None:
    doc = store.create_document(source_bytes=PDF_BYTES, name="crash.pdf", kind="textbook", fmt="pdf")
    store.update_document(doc["id"], status="parsing")
    job_id = jobs.enqueue("parse", {"doc_id": doc["id"]}, dedupe_key=f"parse:{doc['id']}", max_attempts=1)
    claimed = jobs.claim()
    assert claimed is not None and claimed.id == job_id

    # Simulate hard child death while job was running at max_attempts.
    worker.repair_state()
    assert _job_status(job_id) == "failed"
    repaired = store.load_document(doc["id"])
    assert repaired["status"] == "failed"
    assert repaired["error"]

    # Missing source file in parsing state must also fail rather than hang forever.
    orphan = store.create_document(source_bytes=PDF_BYTES, name="gone.pdf", kind="textbook", fmt="pdf")
    store.update_document(orphan["id"], status="parsing")
    store.source_path(orphan["id"], "pdf").unlink()
    worker.repair_state()
    orphan_after = store.load_document(orphan["id"])
    assert orphan_after["status"] == "failed"
    assert "原始文件" in (orphan_after["error"] or "")


# --- stale / missing LanceDB recovery --------------------------------------


def test_stale_lancedb_falls_back_to_bm25_and_requeues_index() -> None:
    doc = _seed_ready_doc(text="反向传播计算链式法则梯度。", index_state="fts")
    # Simulate restoring app.db onto a machine whose LanceDB table belongs to another doc.
    other = _seed_ready_doc(doc_id="bbbbbbbbbbbb", text="完全无关的文档内容。", index_state="none")
    index.current().replace_document(other["id"], store.load_chunks(other["id"]))
    assert not index.current().has_document(doc["id"])

    # Retrieval rescues the query via BM25 instead of returning [].
    hits = asyncio.run(retrieval.retrieve_top_chunks([doc["id"]], "链式法则"))
    assert len(hits) == 1 and hits[0]["doc_id"] == doc["id"]

    # Startup check resets index_state and enqueues an index job for the missing doc.
    main_module._queue_missing_indexes()
    assert store.load_document(doc["id"])["index_state"] == "none"
    assert len(jobs.pending_jobs(f"index:{doc['id']}")) == 1


# --- export hygiene, markdown escaping, obsidian id check, doctor -----------


def test_export_sanitizes_paths_and_markdown_escapes_structure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc = _seed_ready_doc()
    store.update_document(doc["id"], error=f"failed reading {paths.DATA_DIR}/docs/{doc['id']}/source.pdf")
    exported = export.library_export()
    exported_error = exported["documents"][0]["error"]
    assert str(paths.DATA_DIR) not in exported_error
    assert "<local>" in exported_error

    # Markdown escaping neutralizes thematic breaks and 4-space code blocks.
    assert markdown.markdown_text("---").startswith("\\---")
    assert markdown.markdown_text("    code").startswith("   code")

    # Obsidian export rejects invalid doc ids and escapes deck names & tags.
    export_dir = tmp_path / "obsidian"
    export_dir.mkdir()
    monkeypatch.setenv("OBSIDIAN_EXPORT_DIR", str(export_dir))
    with pytest.raises(store.DocumentNotFound):
        obsidian.export_document("../escape")

    deck = cards.create_deck("<b>Deck</b>")
    cards.create_card(front="Q", back="A", deck_id=deck.id, source={"doc_id": doc["id"], "page": 1})
    result = obsidian.export_document(doc["id"])
    body = (export_dir / result["filename"]).read_text(encoding="utf-8")
    assert "\\<b\\>Deck\\</b\\>" in body


def test_doctor_flags_invalid_obsidian_dir_and_reader_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OBSIDIAN_EXPORT_DIR", "relative/not-absolute")
    monkeypatch.setenv("READER_URL", "https://remote.example")
    info = doctor.snapshot()
    rendered = doctor.render(info)

    assert any("Obsidian" in issue for issue in info["issues"])
    assert any("READER_URL" in issue for issue in info["issues"])
    assert "配置无效" in rendered
    assert doctor.exit_code(info) == 1
