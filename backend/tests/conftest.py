"""Every test gets its own empty data directory; nothing touches backend/data."""

from __future__ import annotations

import pytest

from app import db, paths, retrieval


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr(paths, "DATA_DIR", data)
    monkeypatch.setattr(paths, "DOCS_DIR", data / "docs")
    monkeypatch.setattr(paths, "DB_PATH", data / "app.db")
    monkeypatch.setattr(paths, "LANCEDB_DIR", data / "lancedb")
    # Subprocesses spawned by a test must see the same directory.
    monkeypatch.setenv("READER_DATA_DIR", str(data))
    # The layout-model channel is slow to load; tests that need it opt in.
    monkeypatch.setenv("PDF_PARSER", "pymupdf")
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    monkeypatch.delenv("EMBEDDING_BASE_URL", raising=False)
    monkeypatch.delenv("EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_LIGHT_MODEL", raising=False)
    for name in (
        "CONTEXTUAL_RETRIEVAL",
        "CONTEXTUAL_MAX_CHUNKS",
        "CONTEXTUAL_AUTO",
        "RERANK_BASE_URL",
        "RERANK_MODEL",
        "RERANK_API_KEY",
        "TTS_MODEL",
        "TTS_BASE_URL",
        "TTS_API_KEY",
        "TTS_VOICE_A",
        "TTS_VOICE_B",
        "TTS_FORMAT",
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "OPENAI_MODEL",
        "OPENAI_VISION_MODEL",
        "ZOTERO_API_BASE",
        "ZOTERO_DATA_DIR",
        "ZOTERO_LINKED_ATTACHMENT_BASE_DIR",
        "ZOTERO_ALLOWED_ROOTS",
        "ANKI_CONNECT_URL",
        "ANKI_CONNECT_KEY",
        "ANKI_DEFAULT_DECK",
        "ANKI_NOTE_TYPE",
        "READER_URL",
        "OBSIDIAN_EXPORT_DIR",
        "READER_SHUTDOWN_TOKEN",
        "READER_ENV_FILE",
    ):
        monkeypatch.delenv(name, raising=False)
    db.reset_migration_cache()
    retrieval.clear_cache()
    yield data
    retrieval.clear_cache()
    db.reset_migration_cache()
